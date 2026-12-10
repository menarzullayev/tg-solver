"""Characterization of Service.process() before it is cut (service PR 2).

Nothing here changes the code under test. Every test drives process() through the
Base fakes: a temporary data folder, FakeTg for Telegram, FakeLLM for the model
(its calls record the schema, model and timeout). The assertions record what the
code does today: what is sent, what is stored, the job outcome, and the model calls
in order.
"""

from pathlib import Path
from typing import ClassVar
from unittest import mock

import pytest
from rawsql import raw
from wiring import GOOD_UZ, GROUP, QUESTION, Base

from tgsolver.modules.scheduler.application.jobs import PreDoneError
from tgsolver.modules.solve.infrastructure import llm
from tgsolver.modules.storage.domain import retry_policy
from tgsolver.modules.telegram.application.ports import NoMediaError, UnrenderedPagesError
from tgsolver.modules.telegram.domain.disclosure import with_note
from tgsolver.modules.telegram.domain.mcp_protocol import McpError


def sent_kinds(svc):
    return [r[0] for r in raw(svc.store, "SELECT kind FROM sent ORDER BY rowid").fetchall()]


class ReplyTest(Base):
    def test_a_task_in_the_group_is_replied_and_the_job_says_so(self):
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.process()
        assert self.outcomes() == ["replied"]
        assert any("Misol" in t for t in self.tg.texts(GROUP))

    def test_the_model_calls_triage_then_solve_then_verify_with_their_models_and_timeouts(self):
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.process()
        assert self.llm.names()[:3] == ["triage", "solve", "verify"]
        solve = self.llm.calls[1]
        assert solve["model"] == self.svc.cfg["models"]["solve"]
        assert solve["timeout"] == self.svc.timeout("solve")

    def test_the_reply_is_stored_as_a_sent_reply(self):
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.process()
        assert "reply" in sent_kinds(self.svc)


class DraftTest(Base):
    def test_a_chat_that_is_not_live_gets_a_draft_and_no_reply(self):
        self.svc.rt.is_live = lambda chat: False
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.process()
        assert self.outcomes() == ["draft"]
        assert not any("Misol" in t for t in self.tg.texts(GROUP))
        assert self.tg.texts("me")

    def test_a_reply_held_for_replay_goes_to_the_owner_and_writes_no_job_row(self):
        # replay (to_saved) looks at a stored batch: its draft is in Saved Messages,
        # and no job row is written
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.process(to_saved=True)
        assert self.outcomes() == []
        assert not any("Misol" in t for t in self.tg.texts(GROUP))
        assert self.tg.texts("me")

    def test_a_draft_with_a_warning_and_a_reason_says_both(self):
        # warnings and reason together: the reason is kept and the warning is added to it
        self.svc.rt.is_live = lambda chat: False
        self.llm.solve = [self.llm.solved(GOOD_UZ, reading_changed=True)]
        self.process()
        assert self.outcomes() == ["draft"]
        assert "(ham: reading)" in self.job()[1]


class QuestionTest(Base):
    cfg_over: ClassVar[dict] = {"assume_and_state": False}

    def test_a_missing_picture_asks_the_asker_and_the_job_says_asked(self):
        self.llm.solve = [self.llm.solved("", status="need_clarification", question=QUESTION)]
        self.process()
        assert self.outcomes() == ["asked"]
        assert "question" in sent_kinds(self.svc)


class UnsolvedTest(Base):
    def test_a_cannot_solve_answer_leaves_a_note_in_the_owners_drafts(self):
        self.llm.solve = [self.llm.solved("", status="cannot_solve")]
        self.process()
        assert any("yechib bo'lmadi" in t for t in self.tg.texts("me"))
        assert not any("Misol" in t for t in self.tg.texts(GROUP))

    def test_another_unfinished_status_is_a_draft_with_the_status_in_its_reason(self):
        # a status outside UNSOLVED: no note, a draft that names the model's status
        self.llm.solve = [self.llm.solved("", status="model_unsure")]
        self.process()
        assert self.outcomes() == ["draft_model_unsure"]
        assert "model holati: model_unsure" in self.tg.texts("me")[-1]


class ModelErrorTest(Base):
    def test_a_model_error_propagates_and_nothing_is_sent(self):
        # process() does not record the retry itself: the scheduler catches the error and queues
        # the batch
        self.llm.error = llm.LLMError("claude: the shared server restarted; retry the call")
        with pytest.raises(llm.LLMError):
            self.process()
        assert "reply" not in sent_kinds(self.svc)
        assert self.svc.retry_status(GROUP, 11) is None


class LangFixErrorTest(Base):
    cfg_over: ClassVar[dict] = {"languages": {GROUP: "ru"}}

    def test_a_failed_language_fix_is_logged_and_the_reply_stands(self):
        # the group wants Russian, the model wrote Uzbek: the language fix is asked, and its
        # failure is logged
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.llm.lang_fix = [llm.LLMError("lang_fix broke")]
        with self.assertLogs("tgsolver", level="WARNING") as logs:
            self.process()
        assert any("lang_fix failed" in line for line in logs.output)
        assert self.llm.names().count("lang_fix") >= 1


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
        assert self.outcomes() == ["draft"]
        assert "varaqda formula chizilmadi" in self.job()[1]
        assert not any("Misol" in t for t in self.tg.texts(GROUP))


class FailedDownloadTest(Base):
    def run_photo(self, answer):
        self.add(11, text="", media="photo")
        real = self.tg.call

        def call(tool, args, timeout=120):
            return answer if tool == "download_media" else real(tool, args, timeout)

        self.tg.call = call
        self.svc.poll = lambda: None
        self.svc.cycle()

    def test_a_failed_download_waits_in_the_retry_queue(self):
        for answer in (
            "Rate limit exceeded (FloodWait): Telegram requires waiting 30 seconds before "
            "repeating this operation. Do NOT retry immediately (code: MEDIA-ERR-617).",
            "An error occurred (code: MEDIA-ERR-617).",
            "Download failed for message 11.",
            {"ok": False, "error": {"message": "lost"}},
        ):
            with self.subTest(answer=answer):
                self.setUp()
                self.run_photo(answer)
                assert self.outcomes() == []
                assert self.svc.retry_status(GROUP, 11) == "pending"
                assert self.svc.counters["job_failed_infra"] == 1

    def test_only_the_no_media_answer_means_the_photo_is_gone(self):
        self.run_photo("No media found in the specified message.")
        assert self.outcomes() == ["deleted"]


class PictureAsFileTest(Base):
    """The server keeps the suffix of a picture sent as a file and answers where it saved it."""

    def serve(self, suffix, stem=None, folder=None, content=b"picture"):
        real, self.downloads = self.tg.call, 0

        def call(tool, args, timeout=120):
            if tool != "download_media":
                return real(tool, args, timeout)
            self.downloads += 1
            asked = Path(args["file_path"])
            saved = (folder or asked.parent) / f"{stem or asked.stem}{suffix}"
            if content is not None:
                saved.write_bytes(content)
            return f"Media downloaded to {saved}."

        self.tg.call = call

    def test_a_picture_sent_as_a_file_is_solved_with_the_picture(self):
        for suffix in (".jpg", ".png", ".webp", ".jpeg", ".PNG"):
            with self.subTest(suffix=suffix):
                self.setUp()
                self.serve(suffix)
                self.add(11, text="", media=f"document: masala{suffix}")
                with mock.patch.object(self.svc, "ask", wraps=self.svc.ask) as ask:
                    self.svc.process(self.svc.store.rows(GROUP, [11]))
                assert self.outcomes() == ["replied"]
                shown = [(c.args[2], [Path(p).name for p in c.args[7]]) for c in ask.mock_calls]
                name = f"{GROUP}_11{suffix}"
                assert shown == [("triage", [name]), ("solve", [name]), ("verify", [name])]

    def test_the_saved_file_is_found_again_without_a_download(self):
        for suffix in (".jpg", ".png", ".webp", ".jpeg", ".PNG"):
            with self.subTest(suffix=suffix):
                self.setUp()
                self.serve(suffix)
                first = self.svc.download(GROUP, 11)
                assert self.svc.download(GROUP, 11) == first
                assert first.read_bytes() == b"picture"
                assert self.downloads == 1

    def test_an_answer_that_names_another_file_is_an_infrastructure_error(self):
        outside = self.tmp / "elsewhere"
        outside.mkdir()
        for case in (
            {"stem": f"{GROUP}_12"},
            {"stem": f"{GROUP}_111"},
            {"folder": outside},
            {"content": None},  # nothing was written
        ):
            with self.subTest(case=case):
                self.setUp()
                self.serve(".png", **case)
                with pytest.raises(McpError) as e:
                    self.svc.download(GROUP, 11)
                assert not isinstance(e.value, NoMediaError)
                assert retry_policy.classify_error(e.value) == "infra"

    def test_a_file_that_is_no_picture_counts_as_no_media(self):
        # .solve on an old message without a media label asks for whatever it holds
        self.serve(".pdf")
        with pytest.raises(NoMediaError):
            self.svc.download(GROUP, 11)


class AlreadyAnsweredTest(Base):
    def test_a_batch_already_answered_by_us_is_skipped(self):
        self.svc.store.answered_by_me = lambda chat, ids: True
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.process()
        assert self.outcomes() == ["skipped_answered"]
        assert not any("Misol" in t for t in self.tg.texts(GROUP))

    def test_a_stale_batch_is_not_answered(self):
        # older than max_age_minutes (180): the job ends as stale without a model call
        self.add(11, age_seconds=181 * 60)
        self.svc.process(self.svc.store.rows(GROUP, [11]))
        assert self.outcomes() == ["stale"]
        assert self.llm.names() == []


class LookAheadTest(Base):
    def test_a_look_ahead_run_never_ends_the_job(self):
        self.add(11)
        with pytest.raises(PreDoneError):
            self.svc.process(self.svc.store.rows(GROUP, [11]), pre=True)
        assert self.outcomes() == []

    def test_a_look_ahead_that_would_ignore_the_batch_raises_instead(self):
        # the same as above, reached through done() with an ignored outcome
        self.llm.kind = "none"
        self.add(11)
        with pytest.raises(PreDoneError):
            self.svc.process(self.svc.store.rows(GROUP, [11]), pre=True)
        assert self.outcomes() == []


class LookAheadStaleTest(Base):
    def test_a_look_ahead_of_a_stale_batch_raises(self):
        # done() is the one place that raises for a look ahead when the batch ends early (stale
        # here)
        self.add(11, age_seconds=181 * 60)
        with pytest.raises(PreDoneError):
            self.svc.process(self.svc.store.rows(GROUP, [11]), pre=True)
        assert self.llm.names() == []
        assert self.outcomes() == []


class BacklogNotATaskTest(Base):
    def test_a_late_backlog_item_that_is_not_a_task_is_ignored(self):
        self.llm.kind = "question"
        self.process(late=True)
        assert self.outcomes() == ["ignored"]
        assert "backlog: not a task" in self.job()[1]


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
        assert self.outcomes() == ["replied"]
        assert finished == [(GROUP, 11, True)]


class AiNoteOffTest(Base):
    cfg_over: ClassVar[dict] = {"ai_note": False}

    def test_with_the_ai_note_off_the_reply_carries_no_note(self):
        self.llm.solve = [self.llm.solved(GOOD_UZ)]
        self.process()
        assert self.outcomes() == ["replied"]
        note = with_note("").strip()
        reply = " ".join(self.tg.texts(GROUP))
        if note:
            assert note not in reply


class StoreOrderTest(Base):
    def test_what_is_stored_when_the_send_starts(self):
        # the send is observed from inside: no reply row and no job row exist before it, so a crash
        # during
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
        assert seen["sent_rows"] == []
        assert seen["jobs"] == []
        assert self.outcomes() == ["replied"]
        assert "reply" in sent_kinds(self.svc)

    def test_when_the_send_fails_no_reply_is_stored(self):
        self.llm.solve = [self.llm.solved(GOOD_UZ)]

        def failing_send(*a, **k):
            raise RuntimeError("telegram unreachable")

        self.svc.send_answer = failing_send
        with pytest.raises(RuntimeError):
            self.process()
        assert "reply" not in sent_kinds(self.svc)
        assert "replied" not in self.outcomes()
