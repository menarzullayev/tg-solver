"""Answers removed from a group are noticed 10 minutes later (owner, 2026-12-08: KIMYO_S_A removed 952031)."""
import tempfile
import unittest
from pathlib import Path

from tgsolver import survival
from tgsolver.store import Store

T0 = 1_000_000.0


class SurvivalTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / "state.db")
        self.db = self.store.db
        self.addCleanup(self.db.close)               # runs before the folder goes (Windows keeps open files)

    def post(self, chat, msg_id, at):
        self.db.execute("INSERT INTO sent VALUES (?,?,?,?,?,?,?,?,?,?,0)",
                        (chat, msg_id, msg_id, "reply", chat, 1, "1", "t", None, at))
        self.db.commit()

    def test_only_old_enough_unchecked_replies_in_watched_chats_are_due(self):
        self.post("KIMYO_S_A", 10, T0)
        self.post("KIMYO_S_A", 11, T0 + 590)                 # younger than 10 minutes
        self.post("other", 12, T0)                           # NEGATIVE: not a watched chat
        self.assertEqual(survival.due(self.db, ["KIMYO_S_A"], T0 + 600), [("KIMYO_S_A", 10)])
        survival.record(self.db, "KIMYO_S_A", 10, True, T0 + 600)
        self.assertEqual(survival.due(self.db, ["KIMYO_S_A"], T0 + 600), [])          # checked once only

    def test_a_removed_message_is_seen(self):
        self.assertTrue(survival.gone({"ok": True, "data": [{"id": 5, "empty": True}]}, 5))
        self.assertTrue(survival.gone({"ok": True, "data": []}, 5))
        self.assertFalse(survival.gone({"ok": True, "data": [{"id": 5, "text": "x"}]}, 5))   # NEGATIVE: still there

    def test_the_second_removal_in_a_row_is_flagged(self):
        self.assertFalse(survival.record(self.db, "K", 1, False, T0))
        self.assertTrue(survival.record(self.db, "K", 2, False, T0 + 1))
        survival.record(self.db, "K", 3, True, T0 + 2)
        self.assertFalse(survival.record(self.db, "K", 4, False, T0 + 3))            # NEGATIVE: not in a row


if __name__ == "__main__":
    unittest.main()
