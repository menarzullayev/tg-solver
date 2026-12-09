"""`.solve https://t.me/group/123 [note]` written in Saved Messages: solve a group message without writing in the group."""

import unittest
from unittest import mock

from test_control import ME2, OTHER, ControlTest
from tgsolver.modules.telegram.infrastructure import control
from tgsolver.modules.telegram.domain import control_policy


class LinkParseTest(unittest.TestCase):
    def test_the_accepted_forms(self):
        cases = {
            "https://t.me/Kimyo_masala_yech1m/283652": ("Kimyo_masala_yech1m", 283652, ""),
            "t.me/grp_1/55 faqat 41-masala": ("grp_1", 55, "faqat 41-masala"),
            "@grp_1 12 hammasini yech": ("grp_1", 12, "hammasini yech"),
            "https://t.me/grp_1/55?single  izoh\nikkinchi qator": (
                "grp_1",
                55,
                "izoh\nikkinchi qator",
            ),
        }
        for text, want in cases.items():
            self.assertEqual(control.parse_message_link(text), want, text)

    def test_everything_else_is_refused(self):
        for text in (
            "",
            None,
            "hello",
            "t.me/c/123/45",
            "https://t.me/+AbCdEf123",
            "grp_1",
            "grp_1 abc",
            "ab 12",
            "t.me/grp_1/",
        ):
            self.assertIsNone(control.parse_message_link(text), text)

    def test_solve_is_a_saved_messages_command_too(self):
        self.assertIn("solve", control_policy.ME_COMMANDS)
        self.assertIn("solve", control_policy.GROUP_COMMANDS)
        self.assertEqual(
            control_policy.parse_command(".solve t.me/grp_1/5 izoh"), ("solve", "t.me/grp_1/5 izoh")
        )


class SolveLinkTest(ControlTest):
    def setUp(self):
        super().setUp()
        self.solved = []
        self.svc.cmd_solve = lambda cmd, note: self.solved.append((cmd, note))

    def test_a_link_solves_that_message_and_writes_nothing_in_the_group(self):
        answer, _ = self.say(".solve https://t.me/grp/55 faqat 41-masalani yeching")
        ((cmd, note),) = self.solved
        self.assertEqual(cmd, {"chat": "grp", "id": 0, "reply_to": 55})
        self.assertEqual(note, "faqat 41-masalani yeching")
        self.assertIn("Yechish bajarildi", answer)
        self.assertEqual(self.tg.sent("grp"), [])  # nothing was posted in the group by this command
        self.assertEqual(self.tg.deleted(), [])  # and nothing needed deleting

    def test_the_group_name_may_be_written_in_any_case(self):
        self.say(".solve t.me/GRP/9")
        self.assertEqual(self.solved[0][0]["chat"], "grp")  # the watched group's own spelling

    def test_a_group_that_is_not_watched_is_refused(self):
        answer, _ = self.say(".solve t.me/otherchat/55")
        self.assertIn("ro'yxatida yo'q", answer)
        self.assertEqual(self.solved, [])

    def test_a_bad_link_gets_the_usage(self):
        answer, _ = self.say(".solve nima gap")
        self.assertIn("Yozilishi", answer)
        self.assertEqual(self.solved, [])

    def test_a_stranger_cannot_use_it_in_saved_messages(self):
        self.say(".solve t.me/grp/55", sender=OTHER)
        self.assertEqual(self.solved, [])

    def test_the_owners_second_account_can(self):
        self.say(".solve t.me/grp/55", sender=ME2)
        self.assertEqual(len(self.solved), 1)

    def test_the_group_command_still_works_as_a_reply(self):
        self.svc.cmd_solve = mock.Mock()
        self.say(".solve izoh", chat="grp", sender=ME2, reply_to=7)
        self.svc.cmd_solve.assert_called_once()
        self.assertEqual(self.svc.cmd_solve.call_args[0][0]["reply_to"], 7)


if __name__ == "__main__":
    unittest.main()
