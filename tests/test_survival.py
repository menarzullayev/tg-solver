"""Answers removed from a group are noticed 10 minutes later (owner, 2026-12-08: KIMYO_S_A removed 952031)."""

import tempfile
import unittest
from pathlib import Path

from rawsql import raw

from tgsolver.modules.storage.domain import survival_policy
from tgsolver.modules.storage.infrastructure import survival
from tgsolver.modules.storage.infrastructure.store import Store

T0 = 1_000_000.0


class SurvivalTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / "state.db")
        self.db = self.store.db
        self.addCleanup(self.db.close)  # runs before the folder goes (Windows keeps open files)

    def post(self, chat, msg_id, at):
        raw(
            self.store,
            "INSERT INTO sent VALUES (?,?,?,?,?,?,?,?,?,?,0)",
            (chat, msg_id, msg_id, "reply", chat, 1, "1", "t", None, at),
        )

    def test_only_old_enough_unchecked_replies_in_watched_chats_are_due(self):
        self.post("KIMYO_S_A", 10, T0)
        self.post("KIMYO_S_A", 11, T0 + 590)  # younger than 10 minutes
        self.post("other", 12, T0)  # NEGATIVE: not a watched chat
        self.assertEqual(survival.due(self.store, ["KIMYO_S_A"], T0 + 600), [("KIMYO_S_A", 10)])
        survival.record(self.store, "KIMYO_S_A", 10, True, T0 + 600)
        self.assertEqual(survival.due(self.store, ["KIMYO_S_A"], T0 + 600), [])  # checked once only

    def test_a_removed_message_is_seen(self):
        self.assertTrue(survival_policy.gone({"ok": True, "data": [{"id": 5, "empty": True}]}, 5))
        self.assertTrue(survival_policy.gone({"ok": True, "data": []}, 5))
        self.assertTrue(survival_policy.gone({"ok": True, "data": {"results": []}}, 5))
        self.assertFalse(
            survival_policy.gone({"ok": True, "data": [{"id": 5, "text": "x"}]}, 5)
        )  # NEGATIVE: still there

    def test_a_failed_look_is_neither_there_nor_removed(self):
        for answer in (
            {"ok": False, "error": {"code": "CONNECTIONERROR", "message": "lost"}},
            "Rate limit exceeded (local FloodGate): get_messages is in the 'history' bucket.",
            "An error occurred (code: MSG-ERR-617).",
            {},
            None,
        ):
            self.assertIsNone(survival_policy.gone(answer, 5), answer)

    def test_the_second_removal_in_a_row_is_flagged(self):
        self.assertFalse(survival.record(self.store, "K", 1, False, T0))
        self.assertTrue(survival.record(self.store, "K", 2, False, T0 + 1))
        survival.record(self.store, "K", 3, True, T0 + 2)
        self.assertFalse(
            survival.record(self.store, "K", 4, False, T0 + 3)
        )  # NEGATIVE: not in a row


if __name__ == "__main__":
    unittest.main()
