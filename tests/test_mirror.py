"""Media mirror (decision of 2026-11-01): a watched user's media in a private chat -> the same
account's Saved Messages, downloaded and sent again with a caption; history is never copied."""
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from tgsolver import mirror

USER, ME = 8333682330, 1396503733
HER = f"Sevinch (@maxkamova_sevinch) [id={USER}]"
OWNER = f"narzullayev.me (@NarzullayevS) [id={ME}]"


def msg(i, sender, text="[empty]", media=None):
    m = {"id": i, "sender": sender, "date": f"2026-11-01T16:{i % 60:02d}:00+00:00", "text": text}
    if media:
        m["media"] = media
    return m


class FakeTg:
    """Answers like the chigwell server: plain text for downloads and sends."""

    def __init__(self, root):
        self.root, self.msgs, self.calls = Path(root), [], []
        self.fail_download = self.fail_send = False

    def call(self, tool, args, timeout=120):
        self.calls.append((tool, args))
        if tool == "list_messages":
            return {"results": list(reversed(self.msgs))}
        if tool == "download_media":
            if self.fail_download:
                return "No media found in the specified message."
            asked = Path(args["file_path"])
            # like the real server: photos and voice get an extension, a document keeps the asked one
            ext = {"photo": ".jpg", "voice": ".oga"}.get(self.kind(args["message_id"]), "")
            out = asked if asked.suffix else Path(str(asked) + ext)
            out.write_bytes(b"data")
            return f"Media downloaded to {out}."
        if tool == "send_file":
            return "An error occurred (code: SEND-ERR-1)." if self.fail_send else f"File sent to chat {args['chat_id']}."
        raise AssertionError(tool)

    def kind(self, msg_id):
        return next(m.get("media", "") for m in self.msgs if m["id"] == msg_id).split(":")[0]

    def close(self):
        pass

    def sends(self):
        return [a for t, a in self.calls if t == "send_file"]


class MirrorTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tg = FakeTg(tmp.name)
        entry = {"server": "telegram-chigwell-narzullayevs", "chat": USER, "user_id": USER, "label": "Sevinch"}
        self.m = mirror.Mirror([entry], tmp.name, Path(tmp.name) / "state.db", client=lambda s: self.tg)
        self.addCleanup(self.m.close)
        self.tg.msgs = [msg(1, HER, media="photo"), msg(2, OWNER, "salom")]
        self.m.tick()                                   # first look: history only

    def test_history_is_never_copied(self):
        self.assertEqual(self.tg.sends(), [])
        self.m.tick()
        self.assertEqual(self.tg.sends(), [])

    def test_her_new_media_reaches_saved_with_a_caption(self):
        self.tg.msgs += [msg(3, HER, "Shu chizma", media="document: samgasi rektorat gem plan.dwg"),
                         msg(4, HER, media="voice")]
        self.m.tick()
        sends = self.tg.sends()
        self.assertEqual([s["chat_id"] for s in sends], ["me", "me"])
        self.assertEqual(Path(sends[0]["file_path"]).name, "samgasi rektorat gem plan.dwg")
        self.assertIn("Sevinch", sends[0]["caption"])
        self.assertIn("fayl: samgasi rektorat gem plan.dwg", sends[0]["caption"])
        self.assertIn("Shu chizma", sends[0]["caption"])
        self.assertIn("ovozli xabar", sends[1]["caption"])
        self.assertTrue(Path(sends[1]["file_path"]).is_file())        # the copy stays on disk
        self.m.tick()
        self.assertEqual(len(self.tg.sends()), 2)                      # never twice

    def test_text_own_messages_and_link_previews_are_skipped(self):
        self.tg.msgs += [msg(3, HER, "Ehey"), msg(4, OWNER, media="photo"), msg(5, HER, "https://x.uz"),
                         msg(6, HER, media="poll"), msg(7, HER, media="geo"),   # nothing to download
                         msg(8, HER, media="sticker 🥱")]                        # arrives as a bare .tgs file
        self.m.tick()
        self.assertEqual(self.tg.sends(), [])

    def test_a_failed_send_is_retried_then_given_up(self):
        # the server reports failures as text; that must not count as sent
        self.tg.msgs.append(msg(3, HER, media="photo"))
        self.tg.fail_send = True
        for _ in range(5):
            self.m.tick()
        self.assertEqual(len(self.tg.sends()), mirror.MAX_TRIES)
        row = self.m.db.execute("SELECT status, tries FROM mirror WHERE id=3").fetchone()
        self.assertEqual(row, ("failed", mirror.MAX_TRIES))

    def test_a_failed_download_sends_nothing(self):
        self.tg.msgs.append(msg(3, HER, media="photo"))
        self.tg.fail_download = True
        self.m.tick()
        self.assertEqual(self.tg.sends(), [])
        self.tg.fail_download = False
        self.m.tick()                                                  # recovers on the next try
        self.assertEqual(len(self.tg.sends()), 1)


class EmptyChatTest(unittest.TestCase):
    def test_first_media_in_a_new_chat_is_copied(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        tg = FakeTg(tmp.name)
        empty = tg.call
        tg.call = lambda tool, args, timeout=120: ("No messages found matching the criteria."
                                                   if tool == "list_messages" and not tg.msgs else empty(tool, args))
        entry = {"server": "telegram-chigwell-menarzullayev", "chat": USER, "user_id": USER, "label": "Sevinch"}
        m = mirror.Mirror([entry], tmp.name, Path(tmp.name) / "state.db", client=lambda s: tg)
        self.addCleanup(m.close)
        m.tick()                                        # no chat yet: not an error, nothing to remember
        tg.msgs = [msg(1, HER, media="photo")]
        m.tick()
        self.assertEqual(len(tg.sends()), 1)


class CaptionTest(unittest.TestCase):
    def test_long_text_fits_a_caption(self):
        cap = mirror.caption("Sevinch", "photo", {"text": "x" * 3000}, datetime(2026, 11, 1, 21, 40))
        self.assertLessEqual(len(cap), mirror.CAPTION_LIMIT)
        self.assertTrue(cap.startswith("📎 Sevinch · 01.11 21:40 · shaxsiy chat · rasm"))

    def test_odd_file_names_are_made_safe(self):
        t = mirror.target_name
        self.assertEqual(t("srv", 5, 9, "document: ../../a b?.final.PDF"), Path("srv") / "5_9" / "a b_.final.pdf")   # no way out of the folder
        self.assertEqual(t("srv", 5, 9, "document: ..."), Path("srv") / "5_9" / "document")
        self.assertEqual(t("srv", 5, 9, "document: README"), Path("srv") / "5_9" / "README")
        self.assertEqual(t("srv", 5, 9, "photo"), Path("srv") / "5_9" / "photo")
        self.assertEqual(t("srv", 5, 9, "sticker 😂"), Path("srv") / "5_9" / "sticker")


if __name__ == "__main__":
    unittest.main()
