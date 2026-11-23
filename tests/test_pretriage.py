"""DECISION-017: a request is looked at (photos downloaded, triage asked) while its sender still settles, and the loop is
awake exactly when a request is due. The look ahead writes nothing a real job writes and is used only for the very same
messages."""
import json
import time
import unittest

from tests.wiring import GROUP, HER, Base
from tgsolver import watch


class Look(Base):
    cfg_over = {"settle_seconds": 30, "pretriage_delay": 4}

    def look(self):
        """Schedule the look and wait for it to finish."""
        self.svc.schedule_pretriage()
        if self.svc.pre_pool is not None:
            self.svc.pre_pool.shutdown(wait=True)
            self.svc.pre_pool = None

    def rows(self, *ids):
        return self.svc.store.rows(GROUP, list(ids))

    def test_triage_is_asked_once_for_the_same_messages(self):
        self.add(11, age_seconds=10)
        self.look()
        self.assertEqual(self.llm.names(), ["triage"])
        self.add_age_ready = None
        # the same messages, now settled: the real run takes the triage from the look ahead
        self.svc.process(self.rows(11))
        self.assertEqual(self.llm.names().count("triage"), 1)
        self.assertIn("solve", self.llm.names())
        trace = json.loads((self.svc.data / "jobs" / f"{GROUP}_11.json").read_text(encoding="utf-8"))
        self.assertTrue(trace.get("pretriage"))
        self.assertEqual(self.svc.counters["pretriage_used"], 1)

    def test_a_changed_set_of_messages_is_triaged_again(self):
        self.add(11, age_seconds=10)
        self.look()
        self.add(12, age_seconds=0)                      # the sender wrote again: another request now
        self.svc.process(self.rows(11, 12))
        self.assertEqual(self.llm.names().count("triage"), 2)
        self.assertEqual(self.svc.counters["pretriage_used"], 0)

    def test_the_look_writes_nothing_a_job_writes(self):
        self.add(11, age_seconds=10)
        self.look()
        self.assertEqual(self.outcomes(), [])            # no job row
        status = self.svc.store.db.execute("SELECT status FROM messages WHERE id=11").fetchone()[0]
        self.assertEqual(status, "new")                  # still waiting for its real run
        self.assertEqual(self.tg.tools(), [])            # nothing sent, no reaction
        self.assertFalse((self.svc.data / "jobs" / f"{GROUP}_11.json").exists())

    def test_a_none_triage_from_the_look_ends_the_real_job_as_ignored(self):
        self.llm.kind = "none"
        self.add(11, age_seconds=10)
        self.look()
        self.svc.process(self.rows(11))
        self.assertEqual(self.llm.names(), ["triage"])   # no solve, no second triage
        self.assertEqual(self.job()[0], "ignored")

    def test_too_fresh_a_request_is_not_looked_at(self):
        self.add(11, age_seconds=1)                      # another message may follow within pretriage_delay
        self.look()
        self.assertEqual(self.llm.names(), [])

    def test_a_settled_request_is_left_to_the_real_run(self):
        self.add(11, age_seconds=40)
        self.look()
        self.assertEqual(self.llm.names(), [])

    def test_the_same_messages_are_looked_at_only_once(self):
        self.add(11, age_seconds=10)
        self.look()
        self.look()
        self.assertEqual(self.llm.names(), ["triage"])

    def test_off_by_config(self):
        self.svc.cfg["pretriage"] = False
        self.add(11, age_seconds=10)
        self.look()
        self.assertEqual(self.llm.names(), [])

    def test_paused_service_or_blocked_sender_gets_no_look(self):
        self.add(11, age_seconds=10)
        self.svc.rt.paused = True
        self.look()
        self.assertEqual(self.llm.names(), [])
        self.svc.rt.paused = False
        self.svc.rt.blocked[str(HER)] = "x"
        self.look()
        self.assertEqual(self.llm.names(), [])

    def test_saved_messages_are_not_looked_at(self):
        self.add(11, chat=self.svc.me, age_seconds=10)
        self.look()
        self.assertEqual(self.llm.names(), [])

    def test_an_answer_to_our_question_is_not_looked_at_ahead(self):
        self.add(11, age_seconds=10)
        self.svc.store.question_request = lambda chat, replies: (500, [11], 11)
        self.look()
        self.assertEqual(self.llm.names(), [])

    def test_a_failed_look_does_not_stop_the_real_run(self):
        self.add(11, age_seconds=10)
        calls = []

        def broken(*a, **k):
            calls.append(1)
            raise RuntimeError("model down")
        from unittest import mock
        from tgsolver import service
        with mock.patch.object(service.llm, "run", broken):
            self.look()
        self.assertEqual(len(calls), 1)
        self.svc.process(self.rows(11))                  # the real run asks for itself and finishes
        self.assertEqual(self.job()[0], "replied")


class Wake(Base):
    cfg_over = {"settle_seconds": 30, "pretriage_delay": 4}

    def test_nothing_pending_means_the_normal_wait(self):
        self.assertIsNone(self.svc.next_wake())

    def test_the_look_comes_first_then_the_settle(self):
        self.add(11, age_seconds=1)
        wake = self.svc.next_wake()
        self.assertTrue(2.5 < wake < 3.7, wake)          # 4 - 1 + 0.2
        self.add(12, chat=GROUP, sender=8, age_seconds=10)
        self.svc.pre_started[self.svc.pre_key(self.svc.store.rows(GROUP, [12]))] = time.time()
        self.assertTrue(2.5 < self.svc.next_wake() < 3.7)

    def test_after_the_look_only_the_settle_is_awaited(self):
        self.add(11, age_seconds=10)
        self.svc.pre_started[self.svc.pre_key(self.svc.store.rows(GROUP, [11]))] = time.time()
        wake = self.svc.next_wake()
        self.assertTrue(19 < wake < 21, wake)            # 30 - 10 + 0.2

    def test_a_ready_batch_does_not_make_the_loop_spin(self):
        self.add(11, age_seconds=40)
        self.assertIsNone(self.svc.next_wake())

    def test_exact_wake_can_be_switched_off(self):
        self.svc.cfg["exact_wake"] = False
        self.add(11, age_seconds=10)
        self.assertIsNone(self.svc.next_wake())


class Watcher(unittest.TestCase):
    @staticmethod
    def waits(seen):
        """The long-poll timeouts of the wait_for_events calls (get_chat lookups are not waits)."""
        return [a["timeout"] for tool, a, _ in seen if tool == "wait_for_events"]

    def watcher(self, seen):
        def call(tool, args, timeout=120):
            seen.append((tool, dict(args), timeout))
            return {"last_seq": 1, "boot": "b", "events": []}
        w = watch.Watcher(call, wait_seconds=15.0, full_sweep_seconds=1e9, sleep=lambda s: None)
        w.last_sweep = w.clock()                        # no full sweep this time
        return w

    def test_max_wait_shortens_the_long_poll(self):
        seen = []
        self.watcher(seen).due(["a"], 1, max_wait=3.2)
        self.assertEqual(self.waits(seen), [3.2])

    def test_default_is_the_full_wait(self):
        seen = []
        self.watcher(seen).due(["a"], 1)
        self.assertEqual(self.waits(seen), [15.0])

    def test_the_wait_never_exceeds_the_normal_one_nor_drops_below_a_second(self):
        seen = []
        w = self.watcher(seen)
        w.due(["a"], 1, max_wait=500)
        w.due(["a"], 1, max_wait=0.2)
        self.assertEqual(self.waits(seen), [15.0, 1.0])


if __name__ == "__main__":
    unittest.main()
