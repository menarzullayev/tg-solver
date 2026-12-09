"""DECISION-006 T6: solve/verify of different groups run in parallel; one group stays serial and in order; every send
goes through one lock; shared objects (store, MCP client, usage) are thread-safe."""

import json
import sys
import tempfile
import textwrap
import threading
import time
import unittest

from rawsql import raw
from tgsolver.modules.solve.infrastructure import llm
from tgsolver import service
from tgsolver.modules.telegram.infrastructure.mcp_client import McpClient
from tgsolver.modules.storage.infrastructure.store import Store
from wiring import GROUP, HER, ME, Base, FakeTg, make_config
from tgsolver.modules.solve.domain import llm_errors

PAUSE = 0.3


class Probe:
    """A process() stand-in that records when each batch ran and can sleep or fail per chat."""

    def __init__(self, svc):
        self.runs, self.lock, self.svc = [], threading.Lock(), svc
        self.fail = {}
        self.barrier = None  # when set, every batch waits here: "running at the same time" is then an ordering fact

    def __call__(self, batch, **kw):
        ids = [r["id"] for r in batch]
        chat = batch[0]["chat"]
        if self.barrier is not None:
            self.barrier.wait()
        start = time.time()
        time.sleep(PAUSE)
        with self.lock:
            self.runs.append((chat, ids[-1], start, time.time()))
        if chat in self.fail:
            raise self.fail[chat]
        self.svc.store.finish(chat, batch[0]["sender_id"], ids, "replied")


class WorkersBase(Base):
    cfg_over = {"workers": 2, "chats": ["ga", "gb"]}

    def setUp(self):
        super().setUp()
        self.probe = Probe(self.svc)
        self.svc.process = self.probe

    def done(self, chat, i):
        return next(r for r in self.probe.runs if r[0] == chat and r[1] == i)


class OrderAndOverlapTest(WorkersBase):
    def test_one_group_stays_serial_and_in_message_order(self):
        for i, sender in ((30, 3), (10, 1), (20, 2)):  # three senders: three batches in group ga
            self.add(i, chat="ga", sender=sender)
        self.svc.cycle()
        runs = sorted((r for r in self.probe.runs if r[0] == "ga"), key=lambda r: r[2])
        self.assertEqual([r[1] for r in runs], [10, 20, 30])
        for a, b in zip(runs, runs[1:]):
            self.assertLessEqual(a[3], b[2])  # no overlap inside a group

    def test_two_groups_overlap_in_time(self):
        # Both jobs must be inside process() at once: the barrier releases only when two threads arrive.
        # Run one after another, the first would wait here until the liveness timeout and fail the test.
        # No wall-clock bound: under load a time limit measured the machine, not the code (flaky 2.094 > 0.57).
        self.probe.barrier = threading.Barrier(2, timeout=30)
        self.add(10, chat="ga", sender=1)
        self.add(20, chat="gb", sender=2)
        self.svc.cycle()
        a, b = self.done("ga", 10), self.done("gb", 20)
        self.assertLess(a[2], b[3])
        self.assertLess(b[2], a[3])  # each started before the other ended

    def test_workers_1_runs_everything_here_one_after_another(self):
        self.svc.workers = 1
        self.add(10, chat="ga", sender=1)
        self.add(20, chat="gb", sender=2)
        self.svc.cycle()
        a, b = sorted(self.probe.runs, key=lambda r: r[2])
        self.assertLessEqual(a[3], b[2])
        self.assertIsNone(self.svc.pool)  # no thread pool at all: the old behaviour

    def test_a_chat_with_a_running_job_is_left_for_the_next_cycle_without_a_second_thread(self):
        gate = threading.Event()
        seen = []

        def slow(batch, **kw):
            seen.append(batch[-1]["id"])
            gate.wait(5)
            self.svc.store.finish(
                batch[0]["chat"], batch[0]["sender_id"], [r["id"] for r in batch], "replied"
            )

        self.svc.process = slow
        self.add(10, chat="ga", sender=1)
        self.svc.cycle(wait=False)
        time.sleep(0.1)
        self.add(20, chat="ga", sender=2)
        self.svc.cycle(wait=False)  # ga is busy: batch 20 waits
        time.sleep(0.1)
        self.assertEqual(seen, [10])
        gate.set()
        self.svc.join()
        self.svc.cycle()
        self.assertEqual(seen, [10, 20])

    def test_cycle_does_not_wait_when_asked_not_to(self):
        gate = threading.Event()
        self.svc.process = lambda batch, **kw: (gate.wait(10), self.probe(batch))
        self.add(10, chat="ga", sender=1)
        self.svc.cycle(wait=False)
        self.assertEqual(self.probe.runs, [])  # returned while the job is still held
        gate.set()
        self.svc.join()
        self.assertEqual(len(self.probe.runs), 1)


class FailureIsolationTest(WorkersBase):
    def test_an_exception_in_one_worker_stops_nobody_and_loses_no_batch(self):
        self.probe.fail["ga"] = llm_errors.LLMError("opus: timeout after 300s")
        self.add(10, chat="ga", sender=1)
        self.add(20, chat="gb", sender=2)
        self.add(21, chat="gb", sender=3)
        self.svc.cycle()
        self.assertEqual(
            sorted(r[1] for r in self.probe.runs if r[0] == "gb"), [20, 21]
        )  # gb finished both
        self.assertEqual(self.svc.retry_status("ga", 10), "pending")  # ga's batch is in the queue
        self.assertEqual(len(self.svc.store.ready_batches(0)), 1)  # ... and still 'new'
        self.assertEqual(self.svc.inflight, set())

    def test_a_crash_inside_the_failure_handler_still_frees_the_chat(self):
        self.svc.job_failed = lambda batch, e: (_ for _ in ()).throw(RuntimeError("handler broke"))
        self.probe.fail["ga"] = ValueError("x")
        self.add(10, chat="ga", sender=1)
        with self.assertLogs("tgsolver", "ERROR"):
            self.svc.cycle()
        self.assertEqual(self.svc.inflight, set())


class SendLockTest(Base):
    cfg_over = {"workers": 2, "send_gap_seconds": {"gap": 0.25}}

    def setUp(self):
        super().setUp()
        self.tg = self.svc.tg = FakeTg(delay=0.05)

    def hammer(self, chats, n=4):
        errors = []

        def work(chat):
            try:
                for k in range(n):
                    self.svc.send(chat, f"xabar {k}")
            except Exception as e:  # pragma: no cover
                errors.append(e)

        threads = [threading.Thread(target=work, args=(c,)) for c in chats]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        self.assertEqual(errors, [])

    def test_sends_of_different_groups_never_overlap(self):
        self.hammer(["a", "b", "c"])
        self.assertEqual(self.tg.max_active, 1)
        self.assertEqual(len(self.tg.times), 12)

    def test_reactions_and_deletes_share_the_same_lock(self):
        threads = [
            threading.Thread(
                target=lambda: (
                    self.svc.send("a", "x")
                    or self.svc.reactions.call(
                        "send_reaction", {"chat_id": "a", "message_id": 1, "emoji": "x"}
                    )
                )
            )
            for _ in range(3)
        ]
        threads += [
            threading.Thread(
                target=lambda: self.svc.locked_call(
                    "delete_message", {"chat_id": "a", "message_id": 1}
                )
            )
            for _ in range(3)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        self.assertEqual(self.tg.max_active, 1)

    def test_send_gap_is_kept_and_other_groups_keep_sending_during_the_wait(self):
        self.hammer(["gap", "other"], n=3)
        gap_starts = sorted(s for t, c, s, e in self.tg.times if c == "gap")
        self.assertEqual(len(gap_starts), 3)
        for a, b in zip(gap_starts, gap_starts[1:]):
            self.assertGreaterEqual(b - a, 0.25 - 0.02)
        other_ends = [e for t, c, s, e in self.tg.times if c == "other"]
        self.assertLess(
            max(other_ends), max(gap_starts)
        )  # "other" was not held up by the gap's sleep


class SharedStateTest(unittest.TestCase):
    def test_the_store_can_be_used_from_many_threads(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            store = Store(f"{d}/s.db")
            errors = []

            def work(k):
                try:
                    for i in range(40):
                        n = k * 1000 + i
                        store.add(
                            "g",
                            {
                                "id": n,
                                "sender": f"A [id={k}]",
                                "date": "2026-11-17T10:00:00+00:00",
                                "text": "x",
                            },
                            ME,
                        )
                        store.finish("g", k, [n], "replied")
                        store.add_usage(
                            "g",
                            n,
                            "solve",
                            "opus",
                            {
                                "input": 1,
                                "cache_create": 1,
                                "cache_read": 1,
                                "output": 1,
                                "cost": 0.1,
                            },
                        )
                        store.ready_batches(0)
                except Exception as e:
                    errors.append(e)

            threads = [threading.Thread(target=work, args=(k,)) for k in range(1, 6)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(60)
            self.assertEqual(errors, [])
            self.assertEqual(raw(store, "SELECT count(*) FROM jobs").fetchone()[0], 200)
            self.assertEqual(raw(store, "SELECT count(*) FROM usage").fetchone()[0], 200)
            store.db.close()

    def test_usage_is_booked_to_the_thread_that_spent_it(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            svc = service.Service(make_config(d))
            barrier = threading.Barrier(2)

            def fake(model, system, user, schema, images=(), timeout=0, **kw):
                barrier.wait(5)  # both calls are in flight together
                llm.record_usage(
                    {
                        "input": 1,
                        "cache_create": 0,
                        "cache_read": 0,
                        "output": 1,
                        "cost": 1.0 if model == "opus" else 0.01,
                    }
                )
                barrier.wait(5)
                return {}

            real = service.llm.run
            service.llm.run = fake
            try:
                ts = [
                    threading.Thread(
                        target=svc.ask, args=("g", 1, "solve", "opus", "s", "t", {}, ())
                    ),
                    threading.Thread(
                        target=svc.ask, args=("g", 2, "triage", "haiku", "s", "t", {}, ())
                    ),
                ]
                for t in ts:
                    t.start()
                for t in ts:
                    t.join(10)
            finally:
                service.llm.run = real
            rows = {r["stage"]: r["cost"] for r in svc.store.usage_report()}
            self.assertEqual(rows, {"solve": 1.0, "triage": 0.01})
            svc.store.db.close()

    def test_handwritten_fallbacks_are_per_thread(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            svc = service.Service(make_config(d))
            seen = {}

            def work(name):
                svc.last_fallbacks = [name]
                time.sleep(0.1)
                seen[name] = list(svc.last_fallbacks)

            ts = [threading.Thread(target=work, args=(n,)) for n in ("a", "b")]
            for t in ts:
                t.start()
            for t in ts:
                t.join(5)
            self.assertEqual(seen, {"a": ["a"], "b": ["b"]})
            svc.store.db.close()


# A server that answers each request on its own thread, so replies come back out of order.
ASYNC_SERVER = textwrap.dedent("""
    import json, sys, threading, time
    out_lock = threading.Lock()
    def reply(msg, result):
        with out_lock:
            print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}), flush=True)
    def handle(msg):
        if msg["method"] == "initialize":
            return reply(msg, {"protocolVersion": "2024-11-05"})
        args = msg["params"]["arguments"]
        time.sleep(args.get("sleep", 0))
        reply(msg, {"content": [{"type": "text", "text": json.dumps({"n": args["n"]})}]})
    for line in sys.stdin:
        msg = json.loads(line)
        if "id" in msg:
            threading.Thread(target=handle, args=(msg,), daemon=True).start()
""")


class McpThreadSafetyTest(unittest.TestCase):
    def test_concurrent_calls_each_get_their_own_reply_even_out_of_order(self):
        c = McpClient("fake", command=[sys.executable, "-c", ASYNC_SERVER])
        self.addCleanup(c.close)
        c.call("echo", {"n": 0})  # connect first
        results, order = {}, []

        def call(n, sleep):
            results[n] = c.call("echo", {"n": n, "sleep": sleep})
            order.append(n)

        ts = [
            threading.Thread(target=call, args=(1, 0.6)),
            threading.Thread(target=call, args=(2, 0.0)),
            threading.Thread(target=call, args=(3, 0.3)),
        ]
        for t in ts:
            t.start()
        for t in ts:
            t.join(10)
        self.assertEqual(
            results, {1: {"n": 1}, 2: {"n": 2}, 3: {"n": 3}}
        )  # no reply taken by another caller
        self.assertEqual(order, [2, 3, 1])  # and they did overlap

    def test_closing_the_connection_wakes_every_waiting_caller(self):
        c = McpClient("fake", command=[sys.executable, "-c", ASYNC_SERVER])
        self.addCleanup(c.close)
        c.call("echo", {"n": 0})
        errors = []

        def call():
            try:
                c.call("echo", {"n": 1, "sleep": 20}, timeout=30)
            except Exception as e:
                errors.append(str(e))

        ts = [threading.Thread(target=call) for _ in range(2)]
        for t in ts:
            t.start()
        time.sleep(0.5)
        c.close()
        for t in ts:
            t.join(10)
        self.assertEqual(len(errors), 2)
        self.assertTrue(all("closed" in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
