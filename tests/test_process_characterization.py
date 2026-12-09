"""Characterization of Service.process() before it is cut (service PR 2).
Nothing here changes the code under test.

Every test drives process() through the Base fakes: a temporary data folder,
FakeTg for Telegram, FakeLLM for the model (its calls record the schema, model
and timeout). The assertions record what the code does today: what is sent,
what is stored, the job outcome, and which model calls are made in which order.
"""

from typing import ClassVar

import pytest
from rawsql import raw
from wiring import GOOD_UZ, GROUP, QUESTION, Base

from tgsolver.modules.scheduler.application.jobs import PreDoneError
from tgsolver.modules.solve.infrastructure import llm
from tgsolver.modules.telegram.application.ports import UnrenderedPagesError


def expect(actual, expected):
    if actual != expected:
        raise AssertionError(f"{actual!r} != {expected!r}")


def truthy(value):
    if not value:
        raise AssertionError(f"{value!r} is not true")


def falsy(value):
    if value:
        raise AssertionError(f"{value!r} is not false")


def sent_kinds(svc):
    return [r[0] for r in raw(svc.store, "SELECT kind FROM sent ORDER BY rowid").fetchall()]


def has_text(texts, part):
    return any(part in t for t in texts)


class ReplyTest(Base):
    def test_a_task_in_the_group_is_replied_and_the_job_says_so(self):
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.process()
        expect(self.outcomes(), ["replied"])
        truthy(has_text(self.tg.texts(GROUP), "Misol"))

    def test_the_model_calls_triage_then_solve_then_verify_with_their_models_and_timeouts(self):
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.process()
        expect(self.llm.names()[:3], ["triage", "solve", "verify"])
        solve = self.llm.calls[1]
        expect(solve["model"], self.svc.cfg["models"]["solve"])
        expect(solve["timeout"], self.svc.timeout("solve"))

    def test_the_reply_is_stored_as_a_sent_reply(self):
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.process()
        truthy("reply" in sent_kinds(self.svc))


class DraftTest(Base):
    def test_a_chat_that_is_not_live_gets_a_draft_and_no_reply(self):
        self.svc.rt.is_live = lambda chat: False
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.process()
        expect(self.outcomes(), ["draft"])
        falsy(has_text(self.tg.texts(GROUP), "Misol"))
        truthy(self.tg.texts("me"))

    def test_a_reply_held_for_replay_goes_to_the_owner_and_writes_no_job_row(self):
        # replay (to_saved) looks at a stored batch: its draft is in Saved Messages,
        # and no job row is written
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.process(to_saved=True)
        expect(self.outcomes(), [])
        falsy(has_text(self.tg.texts(GROUP), "Misol"))
        truthy(self.tg.texts("me"))


class QuestionTest(Base):
    cfg_over: ClassVar[dict] = {"assume_and_state": False}

    def test_a_missing_picture_asks_the_asker_and_the_job_says_asked(self):
        self.llm.solve = [self.llm.solved("", status="need_clarification", question=QUESTION)]
        self.process()
        expect(self.outcomes(), ["asked"])
        truthy("question" in sent_kinds(self.svc))


class UnsolvedTest(Base):
    def test_a_cannot_solve_answer_leaves_a_note_in_the_owners_drafts(self):
        self.llm.solve = [self.llm.solved("", status="cannot_solve")]
        self.process()
        truthy(has_text(self.tg.texts("me"), "yechib bo'lmadi"))
        falsy(has_text(self.tg.texts(GROUP), "Misol"))


class ModelErrorTest(Base):
    def test_an_infra_error_from_the_model_propagates_and_nothing_is_sent(self):
        # process() does not record the retry itself: the scheduler catches
        # the error and queues the batch
        self.llm.error = llm.LLMError("claude: the shared server restarted; retry the call")
        with pytest.raises(llm.LLMError):
            self.process()
        falsy("reply" in sent_kinds(self.svc))
        expect(self.svc.retry_status(GROUP, 11), None)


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
        expect(self.outcomes(), ["draft"])
        truthy("varaqda formula chizilmadi" in self.job()[1])
        falsy(has_text(self.tg.texts(GROUP), "Misol"))


class AlreadyAnsweredTest(Base):
    def test_a_batch_already_answered_by_us_is_skipped(self):
        self.svc.store.answered_by_me = lambda chat, ids: True
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.process()
        expect(self.outcomes(), ["skipped_answered"])
        falsy(has_text(self.tg.texts(GROUP), "Misol"))

    def test_a_look_ahead_run_never_ends_the_job(self):
        self.add(11)
        with pytest.raises(PreDoneError):
            self.svc.process(self.svc.store.rows(GROUP, [11]), pre=True)
        expect(self.outcomes(), [])


class StoreOrderTest(Base):
    def test_when_the_send_fails_no_reply_is_stored(self):
        self.llm.solve = [self.llm.solved(GOOD_UZ)]

        def failing_send(*a, **k):
            raise RuntimeError("telegram unreachable")

        self.svc.send_answer = failing_send
        with pytest.raises(RuntimeError):
            self.process()
        falsy("reply" in sent_kinds(self.svc))
        falsy("replied" in self.outcomes())

    def test_after_a_successful_send_the_reply_is_stored(self):
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.process()
        truthy("reply" in sent_kinds(self.svc))
