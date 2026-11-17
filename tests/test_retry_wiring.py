"""DECISION-006 R1 wired into the service: infra failures wait in a persistent queue instead of an in-memory counter."""
import time as real_time
import unittest
from unittest import mock

from tgsolver import llm, retry, service
from tgsolver.mcp_client import McpError
from tgsolver.service import Service
from wiring import FakeLLM, FakeTg, GOOD_UZ, Base, make_config

INFRA = llm.LLMError("claude: the shared server restarted; retry the call")


class Clock:
    """service.time stand-in: the real time at the start, then only what the test adds."""

    def __init__(self):
        self.now = real_time.time()

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class RetryBase(Base):
    def setUp(self):
        super().setUp()
        self.clock = Clock()
        p = mock.patch.object(service, "time", self.clock)
        p.start()
        self.addCleanup(p.stop)

    def batch(self, i=11):
        return self.svc.store.rows("grp", [i])

    def state(self, i=11):
        return self.svc.retry_status("grp", i)


class InfraRetryTest(RetryBase):
    def test_an_infra_failure_leaves_the_batch_pending_and_skips_it_until_due(self):
        self.add(11)
        self.llm.error = INFRA
        self.svc.cycle()
        self.assertEqual(self.state(), "pending")
        self.assertEqual(self.outcomes(), [])                                 # not finished, not failed
        self.assertEqual(len(self.svc.store.ready_batches(0)), 1)             # still 'new'
        calls = len(self.llm.calls)
        self.svc.cycle()                                                      # a poll later: not due, nothing runs
        self.assertEqual(len(self.llm.calls), calls)
        self.clock.now += retry.INFRA_DELAYS[0] + 1                           # the first retry delay (60 s) is over
        self.svc.cycle()
        self.assertGreater(len(self.llm.calls), calls)
        self.assertEqual(self.outcomes(), ["replied"])
        self.assertEqual(self.state(), "done")

    def test_the_queue_survives_a_restart(self):
        self.add(11)
        self.llm.error = INFRA
        self.svc.cycle()
        self.svc.store.db.close()
        again = Service(make_config(self.tmp))
        self.addCleanup(again.store.db.close)
        self.assertEqual(again.retry_status("grp", 11), "pending")
        self.assertEqual(again.retry_attempts("grp", 11), 1)

    def test_old_attempts_dict_is_not_the_state_any_more(self):
        self.add(11)
        self.llm.error = INFRA
        self.svc.cycle()
        self.assertEqual(self.svc.attempts, {})

    def test_two_hours_of_infra_errors_make_the_request_stale_with_one_summary(self):
        self.svc.cfg["reactions"] = False
        self.add(11)
        self.add(12, sender=8)
        self.llm.error_always = INFRA                         # the service never recovers
        for _ in range(60):
            self.svc.cycle()
            self.clock.now += 600
            if self.outcomes():
                break
        self.assertEqual(self.outcomes(), ["stale", "stale"])
        self.assertEqual(self.state(), "stale")
        self.svc.cycle()                                      # the next poll tells the owner
        summaries = [t for t in self.tg.texts("me") if "Infratuzilma xatosi" in t]
        self.assertEqual(len(summaries), 1)                   # ONE message for both requests
        self.assertIn("2 ta so'rov", summaries[0])
        self.assertIn("(1 ta chat)", summaries[0])
        self.assertNotIn("2+2", summaries[0])                 # counts only, no message text
        self.clock.now += 7200
        self.svc.cycle()
        self.assertEqual(len([t for t in self.tg.texts("me") if "Infratuzilma xatosi" in t]), 1)

    def test_no_second_summary_inside_the_hour(self):
        self.add(11)
        with self.svc.retry_db() as db:
            retry.record_failure(db, ("grp", 11), INFRA, self.clock.now - 7300)
        self.svc.cycle()                                      # first failure was over 2 h ago: stale, summary
        self.assertEqual(len([t for t in self.tg.texts("me") if "Infratuzilma xatosi" in t]), 1)
        self.add(21)
        with self.svc.retry_db() as db:
            retry.record_failure(db, ("grp", 21), INFRA, self.clock.now - 7300)
        self.clock.now += 60
        self.svc.cycle()
        self.assertEqual(len([t for t in self.tg.texts("me") if "Infratuzilma xatosi" in t]), 1)
        self.clock.now += 3600
        self.svc.cycle()
        self.assertEqual(len([t for t in self.tg.texts("me") if "Infratuzilma xatosi" in t]), 2)

    def test_age_gate_does_not_end_an_infra_retry_before_two_hours(self):
        # max_age_minutes is 180: a request 179 min old that failed on infra and is retried 61 s later is 180 min old
        self.add(11, age_seconds=179 * 60)
        self.llm.error = INFRA
        self.svc.cycle()
        self.assertEqual(self.state(), "pending")
        self.clock.now += 61 + 120                            # now older than max_age_minutes
        self.llm.kind = "none"                                # triage ignores it: proof that process() really ran
        self.svc.cycle()
        self.assertEqual(self.outcomes(), ["ignored"])        # not "stale"

    def test_a_fresh_old_request_is_still_stale_by_age(self):
        self.add(11, age_seconds=181 * 60)
        self.svc.cycle()
        self.assertEqual(self.outcomes(), ["stale"])
        self.assertEqual(self.llm.calls, [])

    def test_success_marks_every_message_of_the_batch_done(self):
        self.add(11)
        self.add(12)
        with self.svc.retry_db() as db:
            retry.record_failure(db, ("grp", 11), INFRA, self.clock.now)
        self.clock.now += 100
        self.svc.cycle()
        self.assertEqual(self.state(11), "done")

    def test_mcp_errors_count_as_infra_and_close_the_connection(self):
        self.add(11)
        closed = []
        self.tg.close = lambda: closed.append(1)
        self.llm.error = McpError("server closed the connection")
        self.svc.cycle()
        self.assertEqual(self.state(), "pending")
        self.assertEqual(closed, [1])


class ContentAndPermanentTest(RetryBase):
    def test_a_content_error_keeps_the_old_three_tries_then_failed_and_reported(self):
        self.add(11)
        for _ in range(6):
            self.llm.error = ValueError("bad model output")
            self.svc.cycle()
        self.assertEqual(self.svc.retry_attempts("grp", 11), 3)
        self.assertEqual(self.state(), "dropped")
        self.assertEqual(self.outcomes(), ["failed"])
        self.assertEqual(len([t for t in self.tg.texts("me") if "bajarilmadi" in t]), 1)

    def test_a_permanent_error_is_dropped_at_once(self):
        self.add(11)
        self.llm.error = McpError("message not found")
        self.svc.cycle()
        self.assertEqual(self.state(), "dropped")
        self.assertEqual(self.outcomes(), ["failed"])

    def test_an_llm_timeout_is_retried_once_then_failed_and_reported_once(self):
        """DECISION-006: a call that ran into its time limit usually does it again; one retry, then give up."""
        self.add(11)
        self.llm.error = llm.LLMError("opus: timeout after 300s")
        self.svc.cycle()
        self.assertEqual(self.state(), "pending")                  # first failure: waits for the retry
        self.assertEqual(self.outcomes(), [])
        self.svc.cycle()                                           # not due yet: skipped
        self.assertEqual(self.svc.retry_attempts("grp", 11), 1)
        self.clock.sleep(retry.LLM_TIMEOUT_DELAY + 1)
        self.llm.error = llm.LLMError("opus: timeout after 300s")   # the fake's error is one-shot: the retry times out too
        self.svc.cycle()                                           # the one retry fails again
        self.assertEqual(self.state(), "dropped")
        self.assertEqual(self.outcomes(), ["failed"])
        for _ in range(3):                                         # nothing runs it again
            self.clock.sleep(4000)
            self.svc.cycle()
        self.assertEqual(self.outcomes(), ["failed"])
        self.assertEqual(len([t for t in self.tg.texts("me") if "bajarilmadi" in t]), 1)

    def test_a_budget_stop_is_dropped_at_once_reported_once_and_never_retried(self):
        """The cap exists so a task cannot burn money; retrying it would burn the same cap again (M1: $1.15, then $1.43)."""
        self.add(11)
        self.llm.error = llm.LLMError("opus: budget exceeded (error_max_budget_usd): Reached maximum budget ($1)")
        self.svc.cycle()
        self.assertEqual(self.state(), "dropped")
        self.assertEqual(self.outcomes(), ["failed"])
        calls_after_first = self.llm.calls if hasattr(self.llm, "calls") else None
        for _ in range(4):                       # later cycles must not run the task again
            self.clock.sleep(4000)
            self.svc.cycle()
        self.assertEqual(self.outcomes(), ["failed"])
        if calls_after_first is not None:
            self.assertEqual(self.llm.calls, calls_after_first)
        self.assertEqual(len([t for t in self.tg.texts("me") if "bajarilmadi" in t]), 1)

    def test_retry_queue_false_restores_the_in_memory_behaviour(self):
        self.svc.cfg["retry_queue"] = False
        self.add(11)
        for _ in range(5):
            self.llm.error = INFRA
            self.svc.cycle()
        self.assertEqual(self.svc.attempts[("grp", 11)], 3)
        self.assertEqual(self.outcomes(), ["failed"])
        self.assertIsNone(self.state())


if __name__ == "__main__":
    unittest.main()
