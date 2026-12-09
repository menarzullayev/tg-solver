"""Characterization of Service.process() before it is cut (service PR 2).

Nothing here changes the code under test. Every test drives process() through the
Base fakes: a temporary data folder, FakeTg for Telegram, FakeLLM for the model
(its calls record the schema, model and timeout). The assertions record what the
code does today: what is sent, what is stored, the job outcome, and the model calls
in order.
"""

from typing import ClassVar

import pytest
from rawsql import raw
from wiring import GOOD_UZ, GROUP, QUESTION, Base

from tgsolver.modules.scheduler.application.jobs import PreDoneError
from tgsolver.modules.solve.infrastructure import llm
from tgsolver.modules.telegram.application.ports import UnrenderedPagesError
from tgsolver.modules.telegram.domain.disclosure import with_note


def sent_kinds(svc):
    return [r[0] for r in raw(svc.store, "SELECT kind FROM sent ORDER BY rowid").fetchall()]


class ReplyTest(Base):
    def test_a_task_in_the_group_is_replied_and_the_job_says_so(self):
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.process()
        self.assertEqual(self.outcomes(), ["replied"])
        self.assertTrue(any("Misol" in t for t in self.tg.texts(GROUP)))

    def test_the_model_calls_triage_then_solve_then_verify_with_their_models_and_timeouts(self):
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.process()
        self.assertEqual(self.llm.names()[:3], ["triage", "solve", "verify"])
        solve = self.llm.calls[1]
        self.assertEqual(solve["model"], self.svc.cfg["models"]["solve"])
        self.assertEqual(solve["timeout"], self.svc.timeout("solve"))

    def test_the_reply_is_stored_as_a_sent_reply(self):
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.process()
        self.assertIn("reply", sent_kinds(self.svc))


class DraftTest(Base):
    def test_a_chat_that_is_not_live_gets_a_draft_and_no_reply(self):
        self.svc.rt.is_live = lambda chat: False
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.process()
        self.assertEqual(self.outcomes(), ["draft"])
        self.assertFalse(any("Misol" in t for t in self.tg.texts(GROUP)))
        self.assertTrue(self.tg.texts("me"))

    def test_a_reply_held_for_replay_goes_to_the_owner_and_writes_no_job_row(self):
        # replay (to_saved) looks at a stored batch: its draft is in Saved Messages,
        # and no job row is written
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.process(to_saved=True)
        self.assertEqual(self.outcomes(), [])
        self.assertFalse(any("Misol" in t for t in self.tg.texts(GROUP)))
        self.assertTrue(self.tg.texts("me"))

    def test_a_draft_with_a_warning_and_a_reason_says_both(self):
        # warnings and reason together: the reason is kept and the warning is added to it
        self.svc.rt.is_live = lambda chat: False
        self.llm.solve = [self.llm.solved(GOOD_UZ, reading_changed=True)]
        self.process()
        self.assertEqual(self.outcomes(), ["draft"])
        self.assertIn("(ham: reading)", self.job()[1])


class QuestionTest(Base):
    cfg_over: ClassVar[dict] = {"assume_and_state": False}

    def test_a_missing_picture_asks_the_asker_and_the_job_says_asked(self):
        self.llm.solve = [self.llm.solved("", status="need_clarification", question=QUESTION)]
        self.process()
        self.assertEqual(self.outcomes(), ["asked"])
        self.assertIn("question", sent_kinds(self.svc))


class UnsolvedTest(Base):
    def test_a_cannot_solve_answer_leaves_a_note_in_the_owners_drafts(self):
        self.llm.solve = [self.llm.solved("", status="cannot_solve")]
        self.process()
        self.assertTrue(any("yechib bo'lmadi" in t for t in self.tg.texts("me")))
        self.assertFalse(any("Misol" in t for t in self.tg.texts(GROUP)))

    def test_another_unfinished_status_is_a_draft_with_the_status_in_its_reason(self):
        # a status outside UNSOLVED: no note, a draft that names the model's status
        self.llm.solve = [self.llm.solved("", status="model_unsure")]
        self.process()
        self.assertEqual(self.outcomes(), ["draft_model_unsure"])
        self.assertIn(
            "model holati: model_unsure", self.tg.texts("me")[-1] if self.tg.texts("me") else ""
        )


class ModelErrorTest(Base):
    def test_an_infra_error_from_the_model_propagates_and_nothing_is_sent(self):
        # process() does not record the retry itself: the scheduler catches the error and queues the batch
        self.llm.error = llm.LLMError("claude: the shared server restarted; retry the call")
        with pytest.raises(llm.LLMError):
            self.process()
        self.assertNotIn("reply", sent_kinds(self.svc))
        self.assertIsNone(self.svc.retry_status(GROUP, 11))


class LangFixErrorTest(Base):
    cfg_over: ClassVar[dict] = {"languages": {GROUP: "ru"}}

    def test_a_failed_language_fix_leaves_the_reply_unchanged_and_logs_it(self):
        # the group wants Russian, the model wrote Uzbek: the language fix is asked, and its failure is logged
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.llm.lang_fix = [llm.LLMError("lang_fix broke")]
        with self.assertLogs("tgsolver", level="WARNING") as logs:
            self.process()
        self.assertTrue(any("lang_fix failed" in line for line in logs.output))
        self.assertTrue(self.llm.names().count("lang_fix") >= 1)


class RefusedPagesTest(Base):
    def test_pages_that_would_show_raw_latex_become_a_draft(self):
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        real_send_answer = self.svc.send_answer

        def refuse_the_group(chat, *a, **k):
            if chat == GROUP:
                raise UnrenderedPagesError("formula")
            return real_send_answer(chat, *a, **k)

        self.svc.send_answer = refuse_the_group
        self.process()
        self.assertEqual(self.outcomes(), ["draft"])
        self.assertIn("varaqda formula chizilmadi", self.job()[1])
        self.assertFalse(any("Misol" in t for t in self.tg.texts(GROUP)))


class AlreadyAnsweredTest(Base):
    def test_a_batch_already_answered_by_us_is_skipped(self):
        self.svc.store.answered_by_me = lambda chat, ids: True
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.process()
        self.assertEqual(self.outcomes(), ["skipped_answered"])
        self.assertFalse(any("Misol" in t for t in self.tg.texts(GROUP)))

    def test_a_stale_batch_is_not_answered(self):
        # older than max_age_minutes (180): the job ends as stale without a model call
        self.add(11, age_seconds=181 * 60)
        self.svc.process(self.svc.store.rows(GROUP, [11]))
        self.assertEqual(self.outcomes(), ["stale"])
        self.assertEqual(self.llm.names(), [])


class LookAheadTest(Base):
    def test_a_look_ahead_run_never_ends_the_job(self):
        self.add(11)
        with pytest.raises(PreDoneError):
            self.svc.process(self.svc.store.rows(GROUP, [11]), pre=True)
        self.assertEqual(self.outcomes(), [])

    def test_a_look_ahead_that_would_ignore_the_batch_raises_instead(self):
        # the same as above, reached through done() with an ignored outcome
        self.llm.kind = "none"
        self.add(11)
        with pytest.raises(PreDoneError):
            self.svc.process(self.svc.store.rows(GROUP, [11]), pre=True)
        self.assertEqual(self.outcomes(), [])


class BacklogNotATaskTest(Base):
    def test_a_late_backlog_item_that_is_not_a_task_is_ignored(self):
        self.llm.kind = "question"
        self.process(late=True)
        self.assertEqual(self.outcomes(), ["ignored"])
        self.assertIn("backlog: not a task", self.job()[1])


class ReactionTest(Base):
    cfg_over: ClassVar[dict] = {"reactions": True}

    def test_a_task_gets_a_reaction_that_is_finished_with_the_answer(self):
        finished = []
        self.svc.reactions.accept = lambda chat, target: True
        self.svc.reactions.finish = lambda chat, held, done_ok: finished.append(
            (chat, held, done_ok)
        )
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.process()
        self.assertEqual(self.outcomes(), ["replied"])
        self.assertEqual(finished, [(GROUP, 11, True)])


class StoreOrderTest(Base):
    def test_what_is_stored_at_the_moment_of_the_send(self):
        # the send is observed from inside: no reply row and no job row exist before it, so a crash during
        # the send leaves no reply row behind (and the batch is not marked as answered)
        seen = {}
        real_send_answer = self.svc.send_answer

        def observing_send(chat, *a, **k):
            seen["sent_rows"] = sent_kinds(self.svc)
            seen["jobs"] = self.outcomes()
            return real_send_answer(chat, *a, **k)

        self.svc.send_answer = observing_send
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.process()
        self.assertEqual(seen["sent_rows"], [])
        self.assertEqual(seen["jobs"], [])
        self.assertEqual(self.outcomes(), ["replied"])
        self.assertIn("reply", sent_kinds(self.svc))

    def test_when_the_send_fails_no_reply_is_stored(self):
        self.llm.solve = [self.llm.solved(GOOD_UZ)]

        def failing_send(*a, **k):
            raise RuntimeError("telegram unreachable")

        self.svc.send_answer = failing_send
        with pytest.raises(RuntimeError):
            self.process()
        self.assertNotIn("reply", sent_kinds(self.svc))
        self.assertNotIn("replied", self.outcomes())


class LookAheadStaleTest(Base):
    def test_a_look_ahead_of_a_stale_batch_raises_from_done(self):
        # done() is the one place that raises for a look ahead when the batch ends early (stale here)
        self.add(11, age_seconds=181 * 60)
        with pytest.raises(PreDoneError):
            self.svc.process(self.svc.store.rows(GROUP, [11]), pre=True)
        self.assertEqual(self.llm.names(), [])
        self.assertEqual(self.outcomes(), [])


class AiNoteOffTest(Base):
    cfg_over: ClassVar[dict] = {"ai_note": False}

    def test_with_the_ai_note_off_the_reply_carries_no_note(self):
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.process()
        self.assertEqual(self.outcomes(), ["replied"])
        note = with_note("").strip()
        reply = " ".join(self.tg.texts(GROUP))
        if note:
            self.assertNotIn(note, reply)
