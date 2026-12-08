"""A watched group the account was removed from stops being watched, and the owner is told; a passing
error leaves it watched (owner decision of 2026-11-09, Kimyo_Sertifikat_Chat)."""

import tempfile
import unittest
from datetime import datetime, timezone

from tgsolver.service import Service

ME = 9


class FakeTg:
    def __init__(self, kind):
        self.kind, self.calls = kind, []

    def call(self, tool, args, timeout=120):
        self.calls.append((tool, args))
        if tool == "list_messages":
            if args["chat_id"] == "gone":
                return "An error occurred (code: GEN-ERR-531)."
            return {
                "results": [
                    {
                        "id": 1,
                        "sender": "X [id=7]",
                        "text": "salom",
                        "date": datetime.now(timezone.utc).isoformat(),
                    }
                ]
            }
        if tool == "get_chat":
            return {"id": 1, "title": "Gone", "type": self.kind}
        return {"sent": True, "message_id": 900}

    def close(self):
        pass

    def sent_to_me(self):
        return [
            a["text"] for t, a in self.calls if t == "send_rich_message" and a["chat_id"] == "me"
        ]


class AccessTest(unittest.TestCase):
    def service(self, kind):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = {
            "data_dir": tmp.name,
            "mcp_server": "x",
            "drafts_chat": "me",
            "my_user_id": ME,
            "owner_ids": [],
            "chats": ["gone", "ok"],
            "live": True,
            "min_confidence": 0.5,
            "settle_seconds": 0,
            "max_attempts": 3,
            "max_age_minutes": 180,
        }
        svc = Service(cfg)
        self.addCleanup(svc.store.db.close)
        svc.tg = FakeTg(kind)
        return svc

    def test_a_removed_account_drops_the_group_and_tells_the_owner(self):
        svc = self.service("ChannelForbidden")
        svc.poll()
        self.assertNotIn("gone", svc.rt.chats)
        self.assertIn("ok", svc.rt.chats)
        (notice,) = svc.tg.sent_to_me()
        self.assertIn("gone", notice)
        self.assertIn(".add gone", notice)

    def test_a_passing_error_keeps_the_group(self):
        svc = self.service("Supergroup")  # the group is fine; the read just failed
        svc.poll()
        self.assertIn("gone", svc.rt.chats)
        self.assertEqual(svc.tg.sent_to_me(), [])

    def test_the_state_is_looked_up_at_most_every_five_minutes(self):
        svc = self.service("Supergroup")
        for _ in range(3):
            svc.poll()
        self.assertEqual(sum(1 for t, _ in svc.tg.calls if t == "get_chat"), 1)


if __name__ == "__main__":
    unittest.main()
