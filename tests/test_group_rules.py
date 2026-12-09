"""DECISION-021: slow mode and reaction permission are read from the group itself."""

import unittest

from tgsolver.modules.telegram.domain import group_rules as grouprules
from tgsolver import service
from tgsolver.modules.telegram.infrastructure import reactions as rx
from wiring import GROUP, Base


def answers(slow=60, banned=True, ok=True):
    def call(tool, args):
        call.calls.append(args["method"])
        if not ok:
            return {"ok": False, "error": {"code": "FLOOD"}}
        chat = {
            "id": 5,
            "access_hash": "123",
            "default_banned_rights": {"send_reactions": True} if banned else {},
        }
        full = {"slowmode_seconds": slow} if slow else {}
        result = (
            {"chats": [chat]}
            if args["method"] == "contacts.ResolveUsername"
            else {"chats": [chat], "full_chat": full}
        )
        return {"ok": True, "data": {"result": result}}

    call.calls = []
    return call


class ReadTest(unittest.TestCase):
    def test_slow_mode_and_reaction_ban_are_read_once_a_day(self):
        call, now = answers(), [1000.0]
        r = grouprules.GroupRules(call, clock=lambda: now[0])
        self.assertEqual(r.get("g"), {"slow": 60, "can_react": False})
        r.get("g")
        self.assertEqual(len(call.calls), 2)
        now[0] += grouprules.REFRESH + 1
        r.get("g")
        self.assertEqual(len(call.calls), 4)

    def test_an_open_group_has_no_limits(self):
        self.assertEqual(grouprules.GroupRules(answers(0, False)).get("g"), grouprules.NO_LIMITS)

    def test_a_failed_read_keeps_the_last_answer_and_is_retried_later(self):
        now = [1000.0]
        r = grouprules.GroupRules(answers(), clock=lambda: now[0])
        r.get("g")
        r.call = answers(ok=False)
        now[0] += grouprules.REFRESH + 1
        self.assertEqual(r.get("g")["slow"], 60)
        now[0] += grouprules.RETRY - 1
        r.get("g")
        self.assertEqual(len(r.call.calls), 1)

    def test_a_group_never_read_has_no_limits(self):
        self.assertEqual(grouprules.GroupRules(answers(ok=False)).get("g"), grouprules.NO_LIMITS)


class ServiceTest(Base):
    def setUp(self):
        super().setUp()
        self.svc.rules.call = answers(slow=60)

    def test_gap_is_slow_mode_plus_five_seconds(self):
        self.assertEqual(self.svc.send_gap(GROUP), 65)

    def test_the_config_overrides_the_group(self):
        self.svc.cfg["send_gap_seconds"] = {GROUP: 6}
        self.assertEqual(self.svc.send_gap(GROUP), 6)

    def test_nothing_is_read_for_a_chat_that_is_not_watched(self):
        self.assertEqual(self.svc.send_gap("someone"), 0)
        self.assertEqual(self.svc.rules.call.calls, [])

    def test_no_reaction_where_members_may_not_react(self):
        self.svc.reactions.enabled = True
        self.assertIsNone(self.svc.reactions.accept(GROUP, 1))
        self.assertEqual(self.tg.calls, [])

    def test_reactions_off_still_wins_without_a_read(self):
        r = rx.Reactions(lambda *a: self.fail("called"), off=[GROUP], may_react=lambda c: True)
        self.assertIsNone(r.accept(GROUP, 1))


class DrawingLimitTest(unittest.TestCase):
    def test_six_drawings_and_every_task_gets_one(self):
        self.assertEqual(service.MAX_FIGURES, 6)
        text = service.prompt("figure")
        self.assertIn("EVERY task gets at least one explaining drawing", text)
        self.assertIn("at most 6", text)
        self.assertIn("at least one explaining drawing", service.prompt("solve"))
