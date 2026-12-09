"""What keeps tokens from being wasted (decisions of 2026-11-05): no hidden context, no model for
small talk, no photos for plain text, and every call counted."""

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from tgsolver import service
from tgsolver.modules.solve.domain import llm_errors
from tgsolver.modules.solve.domain.smalltalk import is_small_talk
from tgsolver.modules.solve.infrastructure import llm
from tgsolver.service import FIRST_LOOK_SCHEMA, TRIAGE_SCHEMA, Service

ROOT = Path(__file__).resolve().parent.parent
GROUP, HER, ME = "grp", 7, 1808327630


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def result_line(**extra):
    return json.dumps(
        {
            "type": "result",
            "is_error": False,
            "structured_output": {"ok": True},
            "total_cost_usd": 0.5,
            **extra,
        }
    )


class HiddenContextTest(unittest.TestCase):
    def run_llm(self, stdout):
        done = mock.Mock(stdout=stdout, stderr="", returncode=0)
        with mock.patch.object(llm.subprocess, "run", return_value=done) as run:
            out = llm.run("haiku", "system", "text", {"type": "object"})
        return out, run.call_args[0][0]

    def test_settings_claude_md_and_memory_are_left_out(self):
        _, cmd = self.run_llm(result_line())
        self.assertEqual(cmd[cmd.index("--setting-sources") + 1], "")

    def test_what_a_call_spent_is_kept(self):
        usage = {
            "input_tokens": 2,
            "cache_creation_input_tokens": 600,
            "cache_read_input_tokens": 40,
            "output_tokens": 9,
        }
        self.run_llm(result_line(usage=usage))
        self.assertEqual(
            llm.last_usage,
            {"input": 2, "cache_create": 600, "cache_read": 40, "output": 9, "cost": 0.5},
        )


class SmallTalkTest(unittest.TestCase):
    def test_greetings_and_thanks(self):
        for text in (
            "Rahmat kattakon",
            "Assalomu alaykum hammaga",
            "ha",
            ".",
            "",
            "[empty]",
            "рахмат ака",
            "👍",
            "Yo'q",
        ):
            self.assertTrue(is_small_talk(text), text)

    def test_russian_thanks(self):
        for text in ("Спасибо большое", "да", "Понятно"):
            self.assertTrue(is_small_talk(text), text)
        for text in ("Помогите с задачей", "Спасибо, а как решить", "да, 3 номер"):
            self.assertFalse(is_small_talk(text), text)

    def test_real_requests_a_wider_filter_lost_are_kept(self):
        for text in (
            "Срочна ёрдам кк",
            "Ёрдам берадганлар лч ёзсн",
            "Iphonde bolmadida saqlab bolmayapti",
            "Assalomu aleykum Koordinatalar usuli haqida malumot kerak edi",
            "Assalomu alaykum Rasmni fayl papkaga otqazishni kim biladi orgatvoreylar",
        ):
            self.assertFalse(is_small_talk(text), text)

    def test_digits_question_marks_and_media_are_kept(self):
        self.assertFalse(is_small_talk("ha 2"))
        self.assertFalse(is_small_talk("ha?"))
        self.assertFalse(is_small_talk("", "photo"))
        self.assertFalse(is_small_talk("rahmat", "photo"))


class FakeTg:
    def __init__(self):
        self.msgs, self.calls = [], []

    def call(self, tool, args, timeout=120):
        self.calls.append(tool)
        if tool == "list_messages":
            return (
                {"results": list(reversed(self.msgs))}
                if args["chat_id"] == GROUP
                else {"results": []}
            )
        return {"sent": True, "message_id": 900, "photos": 0, "blocks": []}

    def close(self):
        pass


class WithService(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        cfg.update(data_dir=tmp.name, chats=[GROUP], mirror=[], handwrite=False, my_user_id=ME)
        self.svc = Service(cfg)
        self.addCleanup(self.svc.store.db.close)
        self.svc.tg = FakeTg()
        self.photo = Path(tmp.name) / "photo.jpg"
        self.photo.write_bytes(b"x")
        self.svc.download = lambda chat, msg_id: self.photo
        self.calls = []
        self.first = "none"

    def fake_run(self, model, system, user, schema, images=(), timeout=0, **kw):
        self.calls.append((schema, list(images), system))
        kind = self.first if schema is FIRST_LOOK_SCHEMA else "none"
        return {"kind": kind, "reason": "r", "reply_to_id": 11, "summary": "s"}

    def add(self, i, text="", media=None):
        self.svc.store.add(
            GROUP,
            {"id": i, "sender": f"G [id={HER}]", "date": now_iso(), "text": text, "media": media},
            ME,
        )

    def process(self, ids, **kw):
        with mock.patch.object(service.llm, "run", self.fake_run):
            self.svc.process(self.svc.store.rows(GROUP, ids), **kw)


class SmallTalkInPollTest(WithService):
    def test_small_talk_is_stored_but_never_batched(self):
        msg = lambda i, text: {
            "id": i,
            "sender": f"Zebo [id={HER}]",
            "text": text,
            "date": now_iso(),
        }
        self.svc.tg.msgs = [msg(1, "eski")]
        self.svc.poll()
        self.svc.tg.msgs += [msg(2, "Rahmat kattakon"), msg(3, "integral yordam kerak")]
        self.svc.poll()
        batches = self.svc.store.ready_batches(0, now=datetime.now().timestamp() + 60)
        self.assertEqual([[r["id"] for r in b] for b in batches], [[3]])
        self.assertEqual(len(self.svc.store.rows(GROUP, [2])), 1)  # still there as context

    def test_our_own_reply_with_no_text_stays_ours(self):
        # a rich message lists as "[empty]"; marked done, it would stop counting as our answer
        own = {
            "id": 2,
            "sender": f"Me [id={ME}]",
            "text": "[empty]",
            "date": now_iso(),
            "reply_to": 1,
        }
        self.svc.tg.msgs = [
            {"id": 1, "sender": f"Zebo [id={HER}]", "text": "eski", "date": now_iso()}
        ]
        self.svc.poll()
        self.svc.tg.msgs.append(own)
        self.svc.poll()
        self.assertEqual(self.svc.store.rows(GROUP, [2])[0]["status"], "me")


class FirstLookTest(WithService):
    def test_chatter_after_a_photo_costs_one_call_without_the_photo(self):
        self.add(10, media="photo")
        self.add(11, "Aka bu yerda kim bor")
        self.process([11])
        self.assertEqual(
            [(s is FIRST_LOOK_SCHEMA, imgs) for s, imgs, _ in self.calls], [(True, [])]
        )

    def test_a_message_about_the_photo_is_asked_again_with_it(self):
        self.first = "needs_image"
        self.add(10, media="photo")
        self.add(11, "shuni ishlab bering")
        self.process([11])
        self.assertEqual(
            [(s is TRIAGE_SCHEMA, imgs) for s, imgs, _ in self.calls],
            [(False, []), (True, [self.photo])],
        )

    def test_a_new_photo_is_seen_at_once(self):
        self.add(11, media="photo")
        self.process([11])
        self.assertEqual(
            [(s is TRIAGE_SCHEMA, imgs) for s, imgs, _ in self.calls], [(True, [self.photo])]
        )

    def test_text_with_no_photos_around_needs_no_first_look(self):
        self.add(11, "integral bor")
        self.process([11])
        self.assertEqual([s is TRIAGE_SCHEMA for s, _, _ in self.calls], [True])

    def test_the_owners_command_always_sees_the_photo(self):
        self.add(10, media="photo")
        self.add(11, "shu")
        calls = []

        def stop_after_triage(model, system, user, schema, images=(), timeout=0, **kw):
            calls.append((schema, list(images)))
            raise llm_errors.LLMError("stop here")

        with (
            mock.patch.object(service.llm, "run", stop_after_triage),
            self.assertRaises(llm_errors.LLMError),
        ):
            self.svc.process(self.svc.store.rows(GROUP, [11]), forced=True)
        self.assertEqual(calls, [(TRIAGE_SCHEMA, [self.photo])])


class CountingTest(WithService):
    def test_a_call_is_counted_even_when_it_fails(self):
        def spends_then_fails(model, system, user, schema, images=(), timeout=0, **kw):
            llm.record_usage(
                {"input": 1, "cache_create": 2, "cache_read": 3, "output": 4, "cost": 0.25}
            )
            raise llm_errors.LLMError("no")

        with (
            mock.patch.object(service.llm, "run", spends_then_fails),
            self.assertRaises(llm_errors.LLMError),
        ):
            self.svc.ask(GROUP, 11, "solve", "opus", "s", "t", {}, (), 1)
        r = self.svc.store.usage_report()[0]
        self.assertEqual(
            (r["stage"], r["model"], r["calls"], r["tokens_in"], r["tokens_out"], r["cost"]),
            ("solve", "opus", 1, 6, 4, 0.25),
        )

    def test_the_report_respects_its_window(self):
        used = {"input": 1, "cache_create": 0, "cache_read": 0, "output": 1, "cost": 1.0}
        self.svc.store.add_usage(GROUP, 1, "triage", "haiku", used, now=100)
        self.assertEqual(len(self.svc.store.usage_report(since=50)), 1)
        self.assertEqual(self.svc.store.usage_report(since=200), [])


if __name__ == "__main__":
    unittest.main()
