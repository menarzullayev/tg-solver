"""Owner decision of 2026-11-09: a reaction while a task is solved, "done" when it is posted."""

import json
import unittest
from unittest import mock

from tgsolver import service
from tgsolver.modules.telegram.infrastructure import reactions as rx
from tests.test_guards import GROUP, GuardTest

ALL = json.dumps({"mode": "all", "emoji": []})
ONLY_THUMB = json.dumps({"mode": "some", "emoji": ["👍"]})  # Milliy_Sertifikat_BMBA
NO_EYES = json.dumps({"mode": "some", "emoji": ["🔥", "✍", "👍"]})  # oliy_matematika_tv-like


class PickTest(unittest.TestCase):
    def test_the_first_allowed_of_the_ladder(self):
        self.assertEqual(rx.pick(json.loads(ALL), rx.ACCEPTED), "👀")
        self.assertEqual(rx.pick({"mode": "default"}, rx.ACCEPTED), "👀")
        self.assertEqual(rx.pick(json.loads(NO_EYES), rx.ACCEPTED), "✍")
        self.assertEqual(rx.pick(json.loads(ONLY_THUMB), rx.ACCEPTED), "👍")
        self.assertEqual(
            rx.pick({"mode": "some", "emoji": ["💯", "🔥"]}, rx.DONE), "💯"
        )  # icc_kimyo_guruh

    def test_nothing_when_nothing_on_the_ladder_is_allowed(self):
        self.assertIsNone(rx.pick({"mode": "none"}, rx.ACCEPTED))
        self.assertIsNone(rx.pick({"mode": "some", "emoji": ["🎄"]}, rx.ACCEPTED))
        self.assertIsNone(rx.pick(None, rx.ACCEPTED))

    def test_no_check_mark_on_the_ladder(self):
        self.assertNotIn("✅", rx.ACCEPTED + rx.DONE)  # not a Telegram reaction

    def test_parse_reads_text_dict_and_wrapped_results(self):
        self.assertEqual(rx.parse(ALL)["mode"], "all")
        self.assertEqual(rx.parse({"result": ALL})["mode"], "all")
        self.assertIsNone(rx.parse("Error: chat not found"))
        self.assertIsNone(rx.parse({"sent": True}))


class SettingCacheTest(unittest.TestCase):
    def test_read_once_a_day(self):
        calls, now = [], [1000.0]
        r = rx.Reactions(lambda t, a: calls.append(t) or ALL, clock=lambda: now[0])
        r.setting("g")
        r.setting("g")
        now[0] += rx.REFRESH + 1
        r.setting("g")
        self.assertEqual(calls, ["get_available_reactions"] * 2)


class OffTest(unittest.TestCase):
    """2026-11-26: Milliy_Sertifikat_BMBA lists a reaction but its members may not react (98 refusals in two weeks)."""

    def test_a_chat_that_is_off_is_never_asked_and_gets_no_reaction(self):
        calls = []
        r = rx.Reactions(lambda t, a: calls.append(t) or ALL, off=["Milliy_Sertifikat_BMBA"])
        self.assertIsNone(r.accept("milliy_sertifikat_bmba", 1))
        self.assertIsNone(r.finish("Milliy_Sertifikat_BMBA", 1, True))
        self.assertEqual(calls, [])

    def test_other_chats_react_as_before(self):
        r = rx.Reactions(
            lambda t, a: ALL if t == "get_available_reactions" else "Reaction sent",
            off=["Milliy_Sertifikat_BMBA"],
        )
        self.assertEqual(r.accept("grp", 1), "👀")


class ServiceReactionTest(GuardTest):
    setting = ALL

    def setUp(self):
        super().setUp()
        fake, outer = self.svc.tg, self

        def call(tool, args, timeout=120):
            fake.calls.append((tool, args))
            if tool == "get_available_reactions":
                return outer.setting
            if tool == "send_reaction":
                if getattr(outer, "broken", False):
                    return "Error: REACTION_INVALID"
                return f"Reaction '{args['emoji']}' sent to message {args['message_id']} in chat {args['chat_id']}."
            if tool == "remove_reaction":
                return "Reaction removed."
            return {"sent": True, "message_id": 900 + len(fake.calls), "blocks": []}

        fake.call = call

    def trail(self):
        return [
            (t, a.get("emoji"))
            for t, a in self.svc.tg.calls
            if t in ("send_reaction", "remove_reaction")
        ]

    def test_a_posted_answer_goes_from_eyes_to_thumbs_up(self):
        self.assertEqual(self.run_request(), [GROUP])
        self.assertEqual(self.trail(), [("send_reaction", "👀"), ("send_reaction", "👍")])
        first = [t for t, _ in self.svc.tg.calls].index("send_reaction")
        self.assertLess(first, [t for t, _ in self.svc.tg.calls].index("send_rich_message"))

    def test_a_draft_takes_the_reaction_off(self):
        self.verify.update(verdict="incorrect", issue_kind="answer", issues="x")
        self.assertEqual(self.run_request(), ["me"])
        self.assertEqual(self.trail(), [("send_reaction", "👀"), ("remove_reaction", None)])

    def test_a_group_that_allows_only_thumbs_up_gets_it_once(self):
        self.setting = ONLY_THUMB
        self.run_request()
        self.assertEqual(self.trail(), [("send_reaction", "👍")])

    def test_a_group_without_eyes_gets_the_next_one(self):
        self.setting = NO_EYES
        self.run_request()
        self.assertEqual(self.trail(), [("send_reaction", "✍"), ("send_reaction", "👍")])

    def test_no_reaction_where_none_is_allowed_and_the_answer_still_goes(self):
        self.setting = json.dumps({"mode": "none", "emoji": []})
        self.assertEqual(self.run_request(), [GROUP])
        self.assertEqual(self.trail(), [])

    def test_a_refused_reaction_never_blocks_the_answer(self):
        self.broken = True
        self.assertEqual(self.run_request(), [GROUP])
        self.assertEqual(self.trail(), [("send_reaction", "👀")])  # tried once, nothing to finish

    def test_chatter_gets_no_reaction(self):
        self.kind = "none"
        self.run_request()
        self.assertEqual(self.trail(), [])

    def test_reactions_can_be_switched_off(self):
        self.svc.reactions.enabled = False
        self.assertEqual(self.run_request(), [GROUP])
        self.assertEqual(self.trail(), [])


class FailurePathsTest(unittest.TestCase):
    """What a failing Telegram call leaves behind: nothing placed, nothing claimed, the answer still goes."""

    def test_an_unreadable_setting_is_remembered_as_none_for_a_day(self):
        calls, now = [], [1000.0]

        def call(tool, args):
            calls.append(tool)
            raise RuntimeError("flood wait")

        r = rx.Reactions(call, clock=lambda: now[0])
        self.assertIsNone(r.setting("g"))
        self.assertIsNone(r.setting("g"))  # NEGATIVE: cached, not asked again
        self.assertEqual(calls, ["get_available_reactions"])
        self.assertIsNone(r.accept("g", 1))  # no setting -> no emoji -> no send

    def test_a_send_that_raises_is_not_placed(self):
        def call(tool, args):
            if tool == "get_available_reactions":
                return ALL
            raise RuntimeError("chat write forbidden")

        r = rx.Reactions(call)
        self.assertIsNone(r.accept("g", 1))
        self.assertNotIn(("g", 1), r.placed)

    def test_a_send_that_is_not_confirmed_is_not_placed(self):
        r = rx.Reactions(lambda t, a: ALL if t == "get_available_reactions" else "Error: no")
        self.assertIsNone(r.accept("g", 1))
        self.assertNotIn(("g", 1), r.placed)

    def test_failed_take_off_is_logged_and_returns_none(self):
        def call(tool, args):
            if tool == "send_reaction":
                return "Reaction set"
            if tool == "get_available_reactions":
                return ALL
            raise RuntimeError("message gone")

        r = rx.Reactions(call)
        self.assertEqual(r.accept("g", 1), "👀")
        self.assertIsNone(r.finish("g", 1, False))  # removal raises; still no crash
        self.assertNotIn(("g", 1), r.placed)

    def test_a_failed_done_reaction_falls_back_to_taking_it_off(self):
        seen = []

        def call(tool, args):
            seen.append(tool)
            if tool == "get_available_reactions":
                return ALL
            if tool == "send_reaction" and args["emoji"] == "👍":
                raise RuntimeError("not allowed")
            if tool == "send_reaction":
                return "Reaction set"
            return "removed"

        r = rx.Reactions(call)
        self.assertEqual(r.accept("g", 1), "👀")
        self.assertIsNone(r.finish("g", 1, True))  # "done" refused -> taken off instead
        self.assertEqual(seen[-1], "remove_reaction")


if __name__ == "__main__":
    unittest.main()
