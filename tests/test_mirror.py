"""Media mirror (decision of 2026-11-01): a watched user's media in a private chat -> the same
account's Saved Messages, downloaded and sent again with a caption; history is never copied."""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from rawsql import raw

from tgsolver.modules.storage.infrastructure import mirror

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
        if tool == "raw_call":
            return self.raw if hasattr(self, "raw") else "{}"
        if tool == "client_call":
            if getattr(self, "fail_client", False):
                from tgsolver.modules.telegram.domain.mcp_protocol import McpError

                raise McpError("client_call boom")
            return {"ok": True}
        if tool == "send_file":
            return (
                "An error occurred (code: SEND-ERR-1)."
                if self.fail_send
                else f"File sent to chat {args['chat_id']}."
            )
        raise AssertionError(tool)

    def kind(self, msg_id):
        return next(m.get("media", "") for m in self.msgs if m["id"] == msg_id).split(":")[0]

    def close(self):
        pass

    def sends(self):
        return [a for t, a in self.calls if t == "send_file"]


RAW_VOICE = {
    "result": {
        "messages": [
            {
                "_": "types.Message",
                "id": 4,
                "media": {
                    "document": {
                        "attributes": [
                            {
                                "_": "types.DocumentAttributeAudio",
                                "voice": True,
                                "duration": 7,
                                "waveform": {"_": "__bytes__", "base64": "AQID"},
                            }
                        ]
                    }
                },
            }
        ]
    }
}


class KindKeptTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tg = FakeTg(tmp.name)
        self.tg.msgs = [msg(1, HER, media="photo")]
        self.m = mirror.Mirror(
            [{"server": "srv", "chat": USER, "user_id": USER, "label": "Sevinch"}],
            tmp.name,
            Path(tmp.name) / "s.db",
            client=lambda server: self.tg,
        )
        self.addCleanup(self.m.close)
        self.m.tick()

    def voice_params(self):
        return next(a for t, a in self.tg.calls if t == "client_call")["params"]

    def test_a_voice_note_keeps_its_length_and_waveform(self):
        self.tg.raw = RAW_VOICE
        self.tg.msgs.append(msg(4, HER, media="voice"))
        self.m.tick()
        p = self.voice_params()
        self.assertEqual((p["duration"], p["waveform"]), (7, {"_": "__bytes__", "base64": "AQID"}))

    def test_without_the_raw_message_the_length_comes_from_the_file(self):
        self.tg.msgs.append(msg(4, HER, media="voice"))
        self.m.tick()
        self.assertNotIn("waveform", self.voice_params())
        self.assertIn("duration", self.voice_params())

    def test_a_failed_voice_send_falls_back_to_a_plain_file(self):
        self.tg.fail_client = True
        self.tg.msgs.append(msg(4, HER, media="voice"))
        self.m.tick()
        self.assertEqual(len(self.tg.sends()), 1)

    def test_a_photo_is_sent_as_a_photo(self):
        self.tg.msgs.append(msg(5, HER, media="photo"))
        self.m.tick()
        self.assertNotIn("force_document", self.tg.sends()[0])

    def test_ogg_length_is_read_from_the_last_page(self):
        f = Path(tempfile.mkdtemp()) / "a.ogg"
        f.write_bytes(b"OggS" + bytes(2) + (96000).to_bytes(8, "little") + bytes(10))
        self.assertEqual(mirror.ogg_seconds(f), 2)
        self.assertEqual(mirror.ogg_seconds(Path(f.parent) / "missing"), 0)


class MirrorTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tg = FakeTg(tmp.name)
        entry = {
            "server": "telegram-chigwell-narzullayevs",
            "chat": USER,
            "user_id": USER,
            "label": "Sevinch",
        }
        self.m = mirror.Mirror(
            [entry], tmp.name, Path(tmp.name) / "state.db", client=lambda s: self.tg
        )
        self.addCleanup(self.m.close)
        self.tg.msgs = [msg(1, HER, media="photo"), msg(2, OWNER, "salom")]
        self.m.tick()  # first look: history only

    def test_history_is_never_copied(self):
        self.assertEqual(self.tg.sends(), [])
        self.m.tick()
        self.assertEqual(self.tg.sends(), [])

    def test_her_new_media_reaches_saved_with_a_caption(self):
        self.tg.msgs += [
            msg(3, HER, "Shu chizma", media="document: samgasi rektorat gem plan.dwg"),
            msg(4, HER, media="voice"),
        ]
        self.m.tick()
        sends = self.tg.sends()
        self.assertEqual(
            [s["chat_id"] for s in sends], ["me"]
        )  # the voice note goes through client_call
        self.assertTrue(sends[0]["force_document"])  # a file stays a file
        self.assertEqual(Path(sends[0]["file_path"]).name, "samgasi rektorat gem plan.dwg")
        self.assertIn("Sevinch", sends[0]["caption"])
        self.assertIn("fayl: samgasi rektorat gem plan.dwg", sends[0]["caption"])
        self.assertIn("Shu chizma", sends[0]["caption"])
        voice = [a for t, a in self.tg.calls if t == "client_call"]
        self.assertEqual([v["method"] for v in voice], ["send_voice"])
        self.assertIn("ovozli xabar", voice[0]["params"]["caption"])
        self.assertTrue(Path(voice[0]["params"]["voice"]).is_file())  # the copy stays on disk
        self.m.tick()
        self.assertEqual(len(self.tg.sends()), 1)  # never twice
        self.assertEqual(len([1 for t, _ in self.tg.calls if t == "client_call"]), 1)

    def test_text_own_messages_and_link_previews_are_skipped(self):
        self.tg.msgs += [
            msg(3, HER, "Ehey"),
            msg(4, OWNER, media="photo"),
            msg(5, HER, "https://x.uz"),
            msg(6, HER, media="poll"),
            msg(7, HER, media="geo"),  # nothing to download
            msg(8, HER, media="sticker 🥱"),
        ]  # arrives as a bare .tgs file
        self.m.tick()
        self.assertEqual(self.tg.sends(), [])

    def test_a_failed_send_is_retried_then_given_up(self):
        # the server reports failures as text; that must not count as sent
        self.tg.msgs.append(msg(3, HER, media="photo"))
        self.tg.fail_send = True
        for _ in range(5):
            self.m.tick()
        self.assertEqual(len(self.tg.sends()), mirror.MAX_TRIES)
        row = raw(self.m, "SELECT status, tries FROM mirror WHERE id=3").fetchone()
        self.assertEqual(row, ("failed", mirror.MAX_TRIES))

    def test_a_failed_download_sends_nothing(self):
        self.tg.msgs.append(msg(3, HER, media="photo"))
        self.tg.fail_download = True
        self.m.tick()
        self.assertEqual(self.tg.sends(), [])
        self.tg.fail_download = False
        self.m.tick()  # recovers on the next try
        self.assertEqual(len(self.tg.sends()), 1)


class EmptyChatTest(unittest.TestCase):
    def test_first_media_in_a_new_chat_is_copied(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        tg = FakeTg(tmp.name)
        empty = tg.call
        tg.call = lambda tool, args, timeout=120: (
            "No messages found matching the criteria."
            if tool == "list_messages" and not tg.msgs
            else empty(tool, args)
        )
        entry = {
            "server": "telegram-chigwell-menarzullayev",
            "chat": USER,
            "user_id": USER,
            "label": "Sevinch",
        }
        m = mirror.Mirror([entry], tmp.name, Path(tmp.name) / "state.db", client=lambda s: tg)
        self.addCleanup(m.close)
        m.tick()  # no chat yet: not an error, nothing to remember
        tg.msgs = [msg(1, HER, media="photo")]
        m.tick()
        self.assertEqual(len(tg.sends()), 1)


class CaptionTest(unittest.TestCase):
    def test_long_text_fits_a_caption(self):
        cap = mirror.caption(
            "Sevinch", "photo", {"text": "x" * 3000}, datetime(2026, 11, 1, 21, 40)
        )
        self.assertLessEqual(len(cap), mirror.CAPTION_LIMIT)
        self.assertTrue(cap.startswith("📎 Sevinch · 01.11 21:40 · shaxsiy chat · rasm"))

    def test_odd_file_names_are_made_safe(self):
        t = mirror.target_name
        self.assertEqual(
            t("srv", 5, 9, "document: ../../a b?.final.PDF"), Path("srv") / "5_9" / "a b_.final.pdf"
        )  # no way out of the folder
        self.assertEqual(t("srv", 5, 9, "document: ..."), Path("srv") / "5_9" / "document")
        self.assertEqual(t("srv", 5, 9, "document: README"), Path("srv") / "5_9" / "README")
        self.assertEqual(t("srv", 5, 9, "photo"), Path("srv") / "5_9" / "photo")
        self.assertEqual(t("srv", 5, 9, "sticker 😂"), Path("srv") / "5_9" / "sticker")


if __name__ == "__main__":
    unittest.main()


class EventTg(FakeTg):
    """FakeTg with the event log of the newer server: one numbered event per new message."""

    def __init__(self, root):
        super().__init__(root)
        self.seq, self.events = 10, []

    def call(self, tool, args, timeout=120):
        if tool == "wait_for_events":
            self.calls.append((tool, args))
            if args.get("after_seq") == -1:
                return {"boot": "b", "gap": False, "last_seq": self.seq, "events": []}
            new = [e for e in self.events if e["seq"] > args["after_seq"]]
            return {"boot": "b", "gap": False, "last_seq": self.seq, "events": new}
        return super().call(tool, args, timeout)

    def arrive(self, m, chat):
        self.msgs.append(m)
        self.seq += 1
        self.events.append({"seq": self.seq, "chat_id": chat, "message_id": m["id"]})

    def reads(self):
        return sum(1 for t, _ in self.calls if t == "list_messages")


class EventMirrorTest(unittest.TestCase):
    """Owner decision of 2026-11-13: a chat is read only when the event log shows a message in it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tg = EventTg(tmp.name)
        entry = {
            "server": "telegram-chigwell-narzullayevs",
            "chat": USER,
            "user_id": USER,
            "label": "Sevinch",
        }
        self.m = mirror.Mirror(
            [entry],
            tmp.name,
            Path(tmp.name) / "state.db",
            client=lambda s: self.tg,
            events=True,
            full_seconds=600,
        )
        self.addCleanup(self.m.close)
        self.tg.msgs = [msg(1, HER, media="photo")]
        self.m.tick()  # first look: reads once, remembers history

    def test_a_quiet_chat_is_not_read(self):
        before = self.tg.reads()
        for _ in range(5):
            self.m.tick()
        self.assertEqual(self.tg.reads(), before)  # NEGATIVE: no event, no history read

    def test_her_new_media_is_read_and_copied(self):
        self.tg.arrive(msg(3, HER, media="photo"), USER)
        self.m.tick()
        self.assertEqual(len(self.tg.sends()), 1)

    def test_an_event_in_another_chat_does_not_read_hers(self):
        before = self.tg.reads()
        self.tg.seq += 1
        self.tg.events.append({"seq": self.tg.seq, "chat_id": 999, "message_id": 5})
        self.m.tick()
        self.assertEqual(self.tg.reads(), before)  # NEGATIVE

    def test_a_failed_copy_is_retried_without_a_new_event(self):
        self.tg.fail_send = True
        self.tg.arrive(msg(3, HER, media="photo"), USER)
        self.m.tick()
        self.tg.fail_send = False
        self.m.tick()  # no new event, but a copy is waiting
        self.assertEqual(len(self.tg.sends()), 2)

    def test_a_server_without_event_tools_is_polled(self):
        class OldTg(FakeTg):
            def call(self, tool, args, timeout=120):
                if tool == "wait_for_events":
                    raise mirror.McpError("wait_for_events: Unknown tool: wait_for_events")
                return super().call(tool, args, timeout)

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        old = OldTg(tmp.name)
        old.msgs = [msg(1, HER, media="photo")]
        entry = {"server": "s", "chat": USER, "user_id": USER, "label": "Sevinch"}
        m = mirror.Mirror(
            [entry], tmp.name, Path(tmp.name) / "state.db", client=lambda s: old, events=True
        )
        self.addCleanup(m.close)
        m.tick()
        m.tick()
        self.assertEqual(sum(1 for t, _ in old.calls if t == "list_messages"), 2)
