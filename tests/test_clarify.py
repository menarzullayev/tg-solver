"""A task with a missing condition gets a short question in the group (decision of 2026-11-06), not silence."""

import json
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from tgsolver import service
from tgsolver.service import SOLVE_SCHEMA, TRIAGE_SCHEMA, Service, clean_question

ROOT = Path(__file__).resolve().parent.parent
GROUP, ME, HER = "grp", 1808327630, 7
QUESTION = "Assalomu alaykum! Rasmda topshiriq sharti ko'rinmayapti, iltimos shartini ham yuboring."


class FakeTg:
    # the real server's words (2026-11-09): the old fake said "Message sent successfully.", so the
    # check for "sent" passed here while every real question was counted as failed
    def __init__(self, reply="Replied to message 11 in chat grp."):
        self.calls, self.posted, self.reply = [], [], reply

    def call(self, tool, args, timeout=120):
        self.calls.append((tool, args))
        if tool == "list_messages":
            return {"results": [{"id": i, "sender": f"Me [id={ME}]"} for i in self.posted]}
        if tool == "reply_to_message":
            if self.reply.startswith(("Replied", "Message sent")):
                self.posted.append(500 + len(self.posted))
            return self.reply
        return {"sent": True, "message_id": 900, "photos": 0, "blocks": []}

    def close(self):
        pass

    def tools(self):
        # reads, not posts: the chat's reaction setting is looked up before a task gets its reaction
        return [t for t, _ in self.calls if t not in ("list_messages", "get_available_reactions")]


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        cfg.update(
            data_dir=tmp.name,
            mirror=[],
            handwrite=False,
            my_user_id=ME,
            chats=[GROUP],
            max_questions_per_hour=2,
            ask_questions=True,
        )  # the mechanism is kept; DECISION-012 switches it off by default
        self.svc = Service(cfg)
        self.addCleanup(self.svc.store.db.close)
        self.svc.tg = FakeTg()
        self.svc.rt.is_live = lambda chat: True
        self.question = QUESTION
        self.kind = "task"

    def fake_run(self, model, system, user, schema, images=(), timeout=0, **kw):
        if schema is TRIAGE_SCHEMA:
            return {"kind": self.kind, "reason": "", "reply_to_id": 11, "summary": "s"}
        self.assertIs(schema, SOLVE_SCHEMA)
        return {
            "status": "need_clarification",
            "problem_statement": "p",
            "final_answer": "",
            "message": "uzun izoh",
            "confidence": 0.1,
            "figures": [],
            "reading_changed": False,
            "question": self.question,
        }

    def add(self, i, **kw):
        self.svc.store.add(
            GROUP,
            {
                "id": i,
                "sender": f"G [id={HER}]",
                "date": datetime.now(timezone.utc).isoformat(),
                "text": "shu",
                **kw,
            },
            ME,
        )

    def run_task(self, i=11, **kw):
        self.add(i)
        with mock.patch.object(service.llm, "run", self.fake_run):
            self.svc.process(self.svc.store.rows(GROUP, [i]), **kw)


class ServerWordsTest(Base):
    def test_the_real_success_text_records_the_question(self):
        self.run_task()
        self.assertEqual(self.svc.store.questions_since(GROUP, 0), 1)
        self.assertEqual(
            self.svc.store.db.execute("SELECT outcome FROM jobs").fetchone()[0], "asked"
        )

    def test_an_error_text_is_still_a_failure(self):
        self.svc.tg = FakeTg("Error replying to message: CHAT_WRITE_FORBIDDEN")
        self.run_task()
        self.assertEqual(self.svc.store.questions_since(GROUP, 0), 0)


class AskTest(Base):
    def test_the_person_gets_the_short_question_as_a_reply(self):
        self.run_task()
        self.assertEqual(self.svc.tg.tools(), ["reply_to_message"])
        args = next(a for t, a in self.svc.tg.calls if t == "reply_to_message")
        self.assertEqual((args["chat_id"], args["message_id"], args["text"]), (GROUP, 11, QUESTION))
        self.assertEqual(self.svc.store.questions_since(GROUP, 0), 1)

    def test_a_bad_question_goes_to_a_draft_instead(self):
        for bad in (
            "",
            "qisqa",
            "$x^2$ nima?",
            "Mana https://t.me/x shartni yuboring iltimos",
            "@odam shartni yuboring iltimos",
            "a" * 301,
            "**Shart** ni yuboring iltimos",
        ):
            self.assertIsNone(clean_question(bad), bad)
        self.question = "$x^2$ nima bo'lishini yozing"
        self.run_task()
        self.assertNotIn("reply_to_message", self.svc.tg.tools())
        self.assertIn("send_rich_message", self.svc.tg.tools())

    def test_a_disagreement_with_our_earlier_answer_stays_with_the_owner(self):
        self.svc.store.record_sent(GROUP, [400], "reply", GROUP, 11, [11], "eski javob")
        self.run_task(forced=True)
        self.assertNotIn("reply_to_message", self.svc.tg.tools())

    def test_someone_checking_a_solution_is_not_asked_for_the_condition(self):
        # 2026-11-06: a member solved another person's task, was asked for its picture, then got an answer of ours
        self.kind = "check"
        self.run_task()
        self.assertNotIn("reply_to_message", self.svc.tg.tools())
        self.assertIn("send_rich_message", self.svc.tg.tools())

    def test_a_group_that_is_not_live_only_gets_a_draft(self):
        self.svc.rt.is_live = lambda chat: False
        self.run_task()
        self.assertNotIn("reply_to_message", self.svc.tg.tools())

    def test_the_hourly_limit_stops_a_run_of_questions(self):
        for i in (11, 12, 13):
            self.run_task(i)
        self.assertEqual(self.svc.tg.tools().count("reply_to_message"), 2)

    def test_old_questions_do_not_count_against_the_limit(self):
        self.svc.store.record_sent(GROUP, [400], "question", GROUP, 5, [5], QUESTION)
        self.assertEqual(self.svc.store.questions_since(GROUP, time.time() + 60), 0)

    def test_a_refused_send_falls_back_to_a_draft(self):
        self.svc.tg = FakeTg("An error occurred (code: X).")
        self.run_task()
        self.assertIn("send_rich_message", self.svc.tg.tools())
        self.assertEqual(self.svc.store.questions_since(GROUP, 0), 0)


class StillOpenTest(Base):
    def test_our_question_does_not_mark_the_task_answered(self):
        self.add(11)
        self.svc.store.add(
            GROUP,
            {
                "id": 12,
                "sender": f"Me [id={ME}]",
                "date": datetime.now(timezone.utc).isoformat(),
                "text": QUESTION,
                "reply_to": 11,
            },
            ME,
        )
        self.svc.store.record_sent(GROUP, [12], "question", GROUP, 11, [11], QUESTION)
        rows = self.svc.store.rows(GROUP, [11, 12])
        text = self.svc.chat_text(rows, [], [])
        self.assertNotIn("ANSWERED", text)
        self.assertIn("still waiting", text)

    def test_a_real_answer_still_marks_it_answered(self):
        self.add(11)
        self.svc.store.add(
            GROUP,
            {
                "id": 12,
                "sender": f"Me [id={ME}]",
                "date": datetime.now(timezone.utc).isoformat(),
                "text": "javob",
                "reply_to": 11,
            },
            ME,
        )
        self.assertIn("ANSWERED", self.svc.chat_text(self.svc.store.rows(GROUP, [11, 12]), [], []))

    def test_an_answer_posted_after_the_new_message_still_marks_the_photo_answered(self):
        # kimyodan_masalalar_guruh 2645780: "Qaravorizla" came 8 s after the photo, our answer to the photo
        # went out before it was looked at, and the photo was solved a second time
        self.add(11, media="photo")
        self.add(12, text="Qaravorizla")
        self.svc.store.add(
            GROUP,
            {
                "id": 13,
                "sender": f"Me [id={ME}]",
                "date": datetime.now(timezone.utc).isoformat(),
                "text": "",  # a rich answer is stored without text
                "reply_to": 11,
            },
            ME,
        )
        store = self.svc.store
        store.record_sent(GROUP, [13], "reply", GROUP, 11, [11], "# Javob")
        text = self.svc.chat_text(store.rows(GROUP, [11]), store.rows(GROUP, [12]), [])
        self.assertIn("id=11", text.split("\n")[1])
        self.assertIn("ANSWERED", text.split("\n")[1])

    def test_the_answer_to_our_question_is_not_blocked(self):
        self.add(11)
        self.svc.store.add(
            GROUP,
            {
                "id": 12,
                "sender": f"Me [id={ME}]",
                "date": datetime.now(timezone.utc).isoformat(),
                "text": QUESTION,
                "reply_to": 11,
            },
            ME,
        )
        self.svc.store.record_sent(GROUP, [12], "question", GROUP, 11, [11], QUESTION)
        self.assertFalse(self.svc.store.answered_by_me(GROUP, [11]))


class AnswerToOurQuestionTest(Base):
    """icc_kimyo_guruh 2649822 (2026-11-11): we asked which tail is a plant; her answer was triaged on its
    own as "not a task" and the task was never solved."""

    def setUp(self):
        super().setUp()
        self.seen = []

    def ask_then_answer(self, reply_to=12, kind="question"):
        self.add(11, media="photo")
        self.svc.store.add(
            GROUP,
            {
                "id": 12,
                "sender": f"Me [id={ME}]",
                "date": datetime.now(timezone.utc).isoformat(),
                "text": QUESTION,
                "reply_to": 11,
            },
            ME,
        )
        self.svc.store.record_sent(GROUP, [12], kind, GROUP, 11, [11], QUESTION)
        self.add(13, text="Sigirquyruq o'simlik", reply_to=reply_to)
        self.kind = "none"  # triage reads the answer alone as no task

        def run(model, system, user, schema, images=(), timeout=0, **kw):
            self.seen.append((schema, user))
            if schema is TRIAGE_SCHEMA or "kind" in schema.get(
                "properties", {}
            ):  # triage or its first look
                return {
                    "kind": self.kind,
                    "reason": "an answer to a question",
                    "reply_to_id": 13,
                    "summary": "s",
                }
            if schema is not SOLVE_SCHEMA:  # the checker
                return {
                    "verdict": "correct",
                    "independent_answer": "42",
                    "issues": "",
                    "figure_ok": True,
                    "bad_figures": [],
                    "statement_matches": True,
                    "contradicts_earlier": False,
                    "issue_kind": "none",
                }
            return {
                "status": "solved",
                "problem_statement": "p",
                "final_answer": "42",
                "message": "**Shart.** p\n\nJavob 42",
                "confidence": 0.1,
                "figures": [],
                "reading_changed": False,
                "question": "",
            }

        with (
            mock.patch.object(service.llm, "run", run),
            mock.patch.object(self.svc, "download", lambda c, i: "x.jpg"),
        ):
            self.svc.process(self.svc.store.rows(GROUP, [13]))
        return json.loads(
            (Path(self.svc.data) / "jobs" / f"{GROUP}_13.json").read_text(encoding="utf-8")
        )

    def test_the_answer_is_solved_together_with_the_task(self):
        trace = self.ask_then_answer()
        self.assertEqual(trace["answers_question"], {"question": 12, "task": 11})
        self.assertEqual(trace["ids"], [11, 13])  # the task photo joins the answer
        self.assertNotEqual(trace["outcome"], "ignored")  # triage said "none", it is solved anyway
        self.assertTrue(any(s is SOLVE_SCHEMA for s, _ in self.seen))

    def test_a_reply_to_an_answer_of_ours_is_not_taken_for_this(self):
        trace = self.ask_then_answer(kind="reply")  # NEGATIVE: 12 was an answer, not a question
        self.assertNotIn("answers_question", trace)
        self.assertEqual(trace["outcome"], "ignored")

    def test_a_reply_to_something_else_is_not_taken_for_this(self):
        trace = self.ask_then_answer(reply_to=11)  # NEGATIVE: replies to the task, not to us
        self.assertNotIn("answers_question", trace)


if __name__ == "__main__":
    unittest.main()


class NoQuestionsByDefaultTest(Base):
    """DECISION-012 (owner, 2026-11-23): the group is never asked a clarifying question unless config
    "ask_questions" is on; the case stays in the owner's drafts and the job is "draft_need_clarification"."""

    def setUp(self):
        super().setUp()
        self.svc.cfg.pop("ask_questions")  # the default of the code, as in config.json

    def test_no_question_reaches_the_group(self):
        self.run_task()
        self.assertNotIn("reply_to_message", self.svc.tg.tools())
        self.assertEqual(self.svc.store.questions_since(GROUP, 0), 0)

    def test_the_case_is_kept_for_the_owner(self):
        self.run_task()
        self.assertEqual(
            self.svc.store.db.execute("SELECT outcome FROM jobs").fetchone()[0],
            "draft_need_clarification",
        )
