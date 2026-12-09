import json
import tempfile
import unittest
from pathlib import Path

from rawsql import raw

from tgsolver.modules.checks.domain.lint import FIGURE_MARK, FIGURE_REF, lint, place_figure
from tgsolver.modules.telegram.domain.mcp_protocol import McpError
from tgsolver.service import Service

TEXT = "# 1-misol\n\n**Shart.** Uchburchak.\n\n{{figure}}\n\n## Yechim\n\n$$a=5$$"


class PlaceFigureTest(unittest.TestCase):
    def test_mark_becomes_the_picture_in_place(self):
        out = place_figure(TEXT, True, "ABC uchburchak")
        blocks = out.split("\n\n")
        self.assertEqual(blocks[2], f"![ABC uchburchak]({FIGURE_REF})")
        self.assertNotIn(FIGURE_MARK, out)
        self.assertEqual(lint(out), [])  # the picture line is phone-safe

    def test_mark_is_removed_when_there_is_no_picture(self):
        out = place_figure(TEXT, False)
        self.assertNotIn(FIGURE_MARK, out)
        self.assertNotIn("tg://", out)
        self.assertEqual(out, TEXT.replace("{{figure}}\n\n", ""))

    def test_missing_mark_puts_picture_after_the_statement(self):
        out = place_figure(TEXT.replace("{{figure}}\n\n", ""), True, "x")
        self.assertEqual(out.split("\n\n")[2], f"![x]({FIGURE_REF})")

    def test_only_one_picture_and_caption_cannot_break_the_link(self):
        out = place_figure(TEXT + "\n\n{{figure}}", True, "a](http://evil) [b")
        self.assertEqual(out.count(FIGURE_REF), 1)
        self.assertEqual(out.count("]("), 1)  # the caption did not smuggle in a second link


class FakeTg:
    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def call(self, tool, args, timeout=120):
        self.calls.append((tool, args))
        return self.reply(args) if callable(self.reply) else self.reply


class SendTest(unittest.TestCase):
    def service(self, reply):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        svc = Service({"data_dir": self.dir.name, "mcp_server": "x", "drafts_chat": "me"})
        self.addCleanup(svc.store.db.close)
        svc.tg = FakeTg(reply)
        return svc

    def test_text_and_picture_go_out_as_one_message(self):
        svc = self.service({"sent": True, "rich": True, "photos": 1})
        svc.send("grp", place_figure(TEXT, True, "t"), reply_to=7, photo=Path("f.png"))
        self.assertEqual(len(svc.tg.calls), 1)
        tool, args = svc.tg.calls[0]
        self.assertEqual(
            (tool, args["reply_to"], args["photos"]), ("send_rich_message", 7, ["f.png"])
        )

    def test_picture_is_attached_only_to_the_part_that_shows_it(self):
        svc = self.service({"sent": True, "photos": 1})
        long_text = place_figure(TEXT, True, "t") + "\n\n" + "\n\n".join(["p" * 900] * 40)
        svc.send("grp", long_text, photo=Path("f.png"))
        self.assertGreater(len(svc.tg.calls), 1)
        self.assertEqual(
            [bool(a["photos"]) for _, a in svc.tg.calls], [True] + [False] * (len(svc.tg.calls) - 1)
        )

    def test_no_picture_means_no_upload(self):
        svc = self.service({"sent": True})
        svc.send("grp", place_figure(TEXT, False))
        self.assertEqual(svc.tg.calls[0][1]["photos"], [])

    def test_server_error_text_is_a_failure_not_a_success(self):
        for bad in (
            "An error occurred (code: GEN-ERR-066).",
            {"sent": False, "reason": "telegram_premium_required"},
            {},
            None,
            "File sent",
        ):
            svc = self.service(bad)
            with self.subTest(bad=bad), self.assertRaises(McpError):
                svc.send("grp", "matn")

    def test_draft_carries_the_picture_too(self):
        svc = self.service({"sent": True, "photos": 1})
        svc.draft("grp", 5, "sabab", place_figure(TEXT, True, "t"), Path("f.png"))
        tool, args = svc.tg.calls[0]
        self.assertEqual(args["chat_id"], "me")
        self.assertIn("https://t.me/grp/5", args["text"])
        self.assertEqual(args["photos"], ["f.png"])


class FailureTest(SendTest):
    CFG = {
        "settle_seconds": 0,
        "max_attempts": 3,
        "max_age_minutes": 180,
        "my_user_id": 9,
        "chats": [],
    }

    def failing_service(self, error):
        from datetime import datetime, timezone

        svc = self.service({"sent": True})
        svc.cfg.update(self.CFG)
        now = datetime.now(timezone.utc).isoformat()
        svc.store.add(
            "grp", {"id": 1, "sender": "A [id=5]", "date": now, "text": "masala"}, my_id=9
        )
        svc.process = lambda batch: (_ for _ in ()).throw(error)
        return svc

    def test_unexpected_error_is_given_up_after_max_attempts_and_reported(self):
        svc = self.failing_service(PermissionError("denied"))
        for _ in range(6):
            svc.cycle()
        self.assertEqual(svc.retry_attempts("grp", 1), 3)  # not 6: it stopped retrying
        self.assertEqual(svc.retry_status("grp", 1), "dropped")
        self.assertEqual(svc.store.ready_batches(0), [])
        job = raw(svc.store, "SELECT outcome, detail FROM jobs").fetchall()
        self.assertEqual([tuple(r) for r in job], [("failed", "denied")])
        notices = [a for t, a in svc.tg.calls if t == "send_rich_message"]
        self.assertEqual(len(notices), 1)  # one notice to the owner
        self.assertIn("t.me/grp/1", notices[0]["text"])

    def test_unreadable_download_is_removed_and_reported_as_an_error(self):
        import builtins
        from unittest import mock

        svc = self.service({"sent": True})
        path = svc.data / "media" / "grp_7.jpg"
        path.write_bytes(b"x")
        real_open = builtins.open

        def deny(file, *a, **k):
            if str(file) == str(path):
                raise PermissionError(13, "Permission denied")
            return real_open(file, *a, **k)

        with mock.patch("builtins.open", deny), self.assertRaises(McpError):
            svc.download("grp", 7)
        self.assertFalse(path.exists())  # dropped, so it is fetched again
        path.write_bytes(b"x")
        self.assertEqual(svc.download("grp", 7), path)  # a readable file passes


if __name__ == "__main__":
    unittest.main()
