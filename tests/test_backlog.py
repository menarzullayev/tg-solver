"""DECISION-021 items 14 and 17: skipped tasks nobody answered are solved late, one at a time."""

import contextlib
import io
import sys
import time
from unittest import mock

from tgsolver import backlog as entry
from tgsolver.modules.scheduler.infrastructure import backlog
from wiring import GROUP, HER, Base
from tgsolver.modules.solve.domain import llm_errors

OTHER = 99


class BacklogBase(Base):
    def stale(self, i, age=36000, **kw):
        self.add(i, age_seconds=age, **kw)
        self.svc.store.finish(GROUP, kw.get("sender", HER), [i], "stale")

    def found(self):
        return backlog.candidates(self.svc.store, [GROUP], time.time() - 7 * 86400)

    def queue(self, *ids):
        self.svc.backlog.save({"items": [{"chat": GROUP, "ids": [i]} for i in ids], "done": []})


class CandidatesTest(BacklogBase):
    def test_one_stale_job_is_split_where_the_person_paused(self):
        for i, age in ((11, 36000), (12, 35950), (13, 20000)):
            self.add(i, age_seconds=age)
        self.svc.store.finish(GROUP, HER, [11, 12, 13], "stale")
        self.assertEqual(self.found(), [(GROUP, [11, 12]), (GROUP, [13])])

    def test_too_old_and_not_stale_are_left_out(self):
        self.stale(11, age=8 * 86400)
        self.add(12, age_seconds=100)
        self.assertEqual(self.found(), [])

    def test_a_task_someone_answered_is_left_out(self):
        self.stale(11)
        self.add(12, sender=OTHER, text="javob 4", reply_to=11)
        self.assertEqual(self.found(), [])

    def test_a_bare_question_mark_or_the_askers_own_reply_is_no_answer(self):
        self.stale(11)
        self.add(12, sender=OTHER, text="❓", reply_to=11)
        self.add(13, text="yordam bering", reply_to=11)
        self.assertEqual(self.found(), [(GROUP, [11])])


class EntryPointTest(BacklogBase):
    """python -m tgsolver.backlog, with the service of the test instead of the configured one."""

    def run_main(self, *argv):
        out = io.StringIO()
        with (
            mock.patch.object(entry, "Service", return_value=self.svc),
            mock.patch.object(sys, "argv", ["backlog", *argv]),
            contextlib.redirect_stdout(out),
        ):
            entry.main()
        return out.getvalue()

    def test_it_queues_the_tasks_once_and_skips_small_talk(self):
        self.stale(11)
        self.stale(12, age=20000, text="rahmat")
        self.assertIn("1 unanswered stale requests, queue now 1", self.run_main())
        self.assertIn("queue now 1", self.run_main("--days", "7"))
        self.assertEqual(self.svc.backlog.load()["items"], [{"chat": GROUP, "ids": [11]}])

    def test_the_report_changes_nothing(self):
        self.queue(11)
        self.assertIn("left 1, done 0", self.run_main("--report"))
        self.assertEqual(self.svc.backlog.load()["items"], [{"chat": GROUP, "ids": [11]}])


class RunTest(BacklogBase):
    def test_an_old_task_is_solved_and_posted_as_a_reply(self):
        self.stale(11)
        self.queue(11)
        self.svc.cycle()
        sent = [a for t, a in self.tg.calls if t == "send_rich_message" and a["chat_id"] == GROUP]
        self.assertEqual(sent[0]["reply_to"], 11)
        self.assertEqual(
            self.svc.backlog.load(),
            {"items": [], "done": [{"chat": GROUP, "ids": [11], "outcome": "replied"}]},
        )

    def test_one_item_per_cycle(self):
        self.stale(11)
        self.stale(12)
        self.queue(11, 12)
        self.svc.cycle()
        self.assertEqual(len(self.svc.backlog.load()["items"]), 1)

    def test_what_is_not_a_task_is_not_answered(self):
        self.llm.kind = "check"
        self.stale(11)
        self.queue(11)
        self.svc.cycle()
        self.assertEqual(self.tg.tools(GROUP), [])
        self.assertEqual(self.svc.backlog.load()["done"][0]["outcome"], "ignored")

    def test_answered_since_the_queue_was_written(self):
        self.stale(11)
        self.queue(11)
        self.add(12, sender=OTHER, text="javob 4", reply_to=11, age_seconds=40000)
        self.svc.store.update(GROUP, 12, status="done")
        self.svc.cycle()
        self.assertEqual(self.svc.backlog.load()["done"][0]["outcome"], "answered_meanwhile")
        self.assertEqual(self.llm.calls, [])

    def test_a_model_error_is_retried_later_and_given_up_after_three_tries(self):
        self.llm.error_always = llm_errors.LLMError("limit")
        self.stale(11)
        self.queue(11)
        for tries in (1, 2, 3):
            self.svc.backlog.wait_until = 0
            self.svc.cycle()
        state = self.svc.backlog.load()
        self.assertEqual((state["items"], state["done"][0]["outcome"]), ([], "failed"))

    def test_nothing_runs_while_waiting_after_an_error(self):
        self.stale(11)
        self.queue(11)
        self.svc.backlog.wait_until = time.time() + 60
        self.svc.cycle()
        self.assertEqual(self.llm.calls, [])


class EdgeTest(BacklogBase):
    def test_no_queue_file_means_an_empty_queue(self):
        self.assertEqual(self.svc.backlog.load(), {"items": [], "done": []})

    def test_a_chat_without_stale_jobs_gives_no_candidates(self):
        self.add(11, age_seconds=100)
        self.assertEqual(self.found(), [])

    def test_an_unexpected_error_drops_the_item_and_keeps_its_text(self):
        self.stale(11)
        self.queue(11)
        boom = RuntimeError("disk gone")
        with mock.patch.object(self.svc, "process", side_effect=boom):
            self.svc.cycle()
        state = self.svc.backlog.load()
        self.assertEqual(state["items"], [])
        self.assertEqual(state["done"][0]["outcome"], "error: disk gone")

    def test_add_job_does_not_schedule_a_chat_that_is_not_live(self):
        self.queue(11)
        with mock.patch.object(self.svc.rt, "is_live", return_value=False):
            groups = {}
            self.svc.backlog.add_job(groups, busy=set())
        self.assertEqual(groups, {})
        self.assertFalse(self.svc.backlog.running)

    def test_report_prints_one_line_per_finished_item(self):
        self.stale(11)
        self.svc.backlog.save(
            {
                "items": [],
                "done": [{"chat": GROUP, "ids": [11], "outcome": "ignored"}],
            }
        )
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            backlog.report(self.svc)
        lines = out.getvalue().splitlines()
        self.assertEqual(lines[0], "left 0, done 1")
        self.assertEqual(lines[1], f"{GROUP} | 11 | ignored | -")
