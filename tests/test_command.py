import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from tgsolver.modules.telegram.domain.mcp_protocol import McpError
from tgsolver.service import Service, command_note

T0 = datetime(2026, 10, 1, 14, 53, tzinfo=timezone.utc)
ME, ASKER, OTHER = 9, 5, 6


def ctx(i, sender_id, seconds, text="[empty]", **kw):
    return {
        "id": i,
        "sender": f"U{sender_id}",
        "sender_id": sender_id,
        "text": text,
        "date": (T0 + timedelta(seconds=seconds)).isoformat(),
        **kw,
    }


class FakeTg:
    """Old thread: asker's greeting + photo, someone else's chatter, a late asker message."""

    CONTEXT = [
        ctx(98, OTHER, -400, "salom"),
        ctx(99, ASKER, -30, "Assalomu alaykum"),
        ctx(100, ASKER, 0, "34 ni ishlab bering"),
        ctx(101, OTHER, 20, "men ham bilmayman"),
        ctx(102, ASKER, 3600, "hech kim yo'qmi"),
    ]
    WITH_PHOTO = {100}
    delete_fails = False

    def __init__(self, data):
        self.data, self.calls, self.fetch = data, [], []

    def call(self, tool, args, timeout=120):
        self.calls.append((tool, args))
        if tool == "list_messages":
            return {"results": self.fetch if args["chat_id"] == "grp" else []}
        if tool == "get_message_context":
            hit = any(m["id"] == args["message_id"] for m in self.CONTEXT)
            return {"results": self.CONTEXT} if hit else "Message not found."
        if tool == "download_media":
            if args["message_id"] in self.WITH_PHOTO:
                with open(args["file_path"], "wb") as f:
                    f.write(b"jpg")
                return f"Media downloaded to {args['file_path']}."
            return "No media found in the specified message."
        if tool == "send_rich_message":
            return {"sent": True}
        if tool == "delete_message":
            if self.delete_fails:
                raise McpError("no rights")
            return "Message deleted."
        raise AssertionError(tool)

    def close(self):
        pass


class CommandNoteTest(unittest.TestCase):
    def test_recognises_the_command_and_its_note(self):
        self.assertEqual(command_note(".solve"), "")
        self.assertEqual(
            command_note("  .SOLVE  faqat 34-masala, qisqa "), "faqat 34-masala, qisqa"
        )
        self.assertEqual(command_note(".solve\n2-variant uchun"), "2-variant uchun")
        self.assertEqual(len(command_note(".solve " + "x" * 900)), 500)

    def test_other_text_is_not_a_command(self):
        for text in (
            "",
            None,
            "solve",
            ".solved it",
            ".solver",
            "men .solve yozdim",
            "/solve",
            "[empty]",
        ):
            with self.subTest(text=text):
                self.assertIsNone(command_note(text))


class CommandTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.svc = Service(
            {
                "data_dir": self.dir.name,
                "mcp_server": "x",
                "drafts_chat": "me",
                "my_user_id": ME,
                "chats": ["grp"],
                "settle_seconds": 0,
                "max_attempts": 3,
                "max_age_minutes": 180,
            }
        )
        self.addCleanup(self.svc.store.db.close)
        self.tg = self.svc.tg = FakeTg(self.dir.name)
        self.processed = []
        self.svc.process = lambda batch, **kw: self.processed.append(
            ([r["id"] for r in batch], kw, {r["id"]: r["media"] for r in batch})
        )
        now = datetime.now(timezone.utc).isoformat()
        self.msg = lambda i, sid, text, **kw: {
            "id": i,
            "sender": f"U [id={sid}]",
            "date": now,
            "text": text,
            **kw,
        }
        self.tg.fetch = [self.msg(500, OTHER, "eski tarix")]
        self.svc.cycle()  # first run: history is only remembered

    def give(self, *messages):
        self.tg.fetch = list(messages)
        self.svc.cycle()

    def test_owner_reply_solves_the_old_message_with_its_neighbours(self):
        self.give(self.msg(501, ME, ".solve faqat 34-masala", reply_to=100))
        ((ids, kw, media),) = self.processed
        self.assertEqual(
            ids, [99, 100]
        )  # greeting + request; not 101 (other person), not 102 (an hour later)
        self.assertEqual(kw, {"forced": True, "owner_note": "faqat 34-masala", "target_id": 100})
        self.assertEqual(
            media, {99: None, 100: "photo"}
        )  # the photo was found although the listing had no label
        self.assertEqual(self.svc.store.commands(), [])  # handled once
        self.svc.cycle()
        self.assertEqual(len(self.processed), 1)

    def deleted(self):
        return [a["message_id"] for t, a in self.tg.calls if t == "delete_message"]

    def test_command_message_is_deleted_once_and_nothing_else(self):
        self.give(self.msg(501, ME, ".solve", reply_to=100))
        self.svc.cycle()
        self.assertEqual(self.deleted(), [501])  # the command, not the target (100), and only once
        order = [t for t, _ in self.tg.calls if t in ("delete_message", "get_message_context")]
        self.assertEqual(
            order, ["delete_message", "get_message_context"]
        )  # as soon as it is picked up

    def test_nothing_is_deleted_for_other_people_or_ordinary_messages(self):
        self.give(
            self.msg(501, OTHER, ".solve", reply_to=100), self.msg(502, ME, "rahmat", reply_to=100)
        )
        self.assertEqual(self.deleted(), [])

    def test_delete_guard_refuses_rows_that_are_not_the_owners_command(self):
        for row in (
            {"chat": "grp", "id": 7, "sender_id": OTHER, "status": "cmd", "text": ".solve"},
            {"chat": "grp", "id": 8, "sender_id": ME, "status": "new", "text": ".solve"},
            {"chat": "grp", "id": 9, "sender_id": ME, "status": "cmd", "text": "salom"},
        ):
            self.svc.delete_command(row)
        self.assertEqual(self.deleted(), [])

    def test_failed_delete_does_not_stop_the_solving_and_is_not_retried(self):
        self.tg.delete_fails = True
        self.give(self.msg(501, ME, ".solve", reply_to=100))
        self.assertEqual(len(self.processed), 1)
        self.svc.cycle()
        self.assertEqual(len(self.deleted()), 1)

    def test_delete_can_be_switched_off(self):
        self.svc.cfg["delete_command"] = False
        self.give(self.msg(501, ME, ".solve", reply_to=100))
        self.assertEqual(self.deleted(), [])
        self.assertEqual(len(self.processed), 1)

    def test_only_the_owner_can_command(self):
        self.give(self.msg(501, OTHER, ".solve hammasini yech", reply_to=100))
        self.assertEqual(self.svc.store.commands(), [])
        self.assertFalse(any(kw.get("forced") for _, kw, _ in self.processed))
        self.assertNotIn("get_message_context", [t for t, _ in self.tg.calls])

    def test_owner_message_that_is_not_the_command_does_nothing(self):
        self.give(
            self.msg(501, ME, "bu masalani .solve qilaman", reply_to=100),
            self.msg(502, ME, "rahmat"),
        )
        self.assertEqual(self.processed, [])

    def test_command_without_a_reply_only_tells_the_owner(self):
        self.give(self.msg(501, ME, ".solve"))
        self.assertEqual(self.processed, [])
        tool, args = self.tg.calls[-1]
        self.assertEqual((tool, args["chat_id"]), ("send_rich_message", "me"))
        self.assertIn("reply qilib", args["text"])
        self.assertEqual(self.svc.store.commands(), [])

    def test_missing_target_is_given_up_at_once_and_reported(self):
        # R1: "message not found" is a permanent error (retry.classify_error): one attempt, no retries
        self.give(self.msg(501, ME, ".solve", reply_to=77777))
        for _ in range(5):
            self.svc.cycle()
        self.assertEqual(self.svc.retry_attempts("grp", 501), 1)
        self.assertEqual(self.svc.retry_status("grp", 501), "dropped")
        self.assertEqual(self.svc.store.commands(), [])
        notices = [a["text"] for t, a in self.tg.calls if t == "send_rich_message"]
        self.assertEqual(len(notices), 1)  # told once, not on every cycle
        self.assertIn("bajarilmadi", notices[0])


if __name__ == "__main__":
    unittest.main()
