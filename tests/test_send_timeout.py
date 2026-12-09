"""2026-11-20: a send that timed out but was delivered must not be sent again, and a failed confirmation of a command must
not run the command again (kimyodan_masalalar_guruh 2643860: the fallback hit the slowmode, the job failed, the task was
solved a second time)."""

import time
import unittest
from datetime import datetime, timezone
from unittest import mock

from test_control import ControlTest
from tgsolver.modules.telegram.domain.mcp_protocol import McpError
from tgsolver.service import Service


def iso(ago=0):
    return datetime.fromtimestamp(time.time() - ago, timezone.utc).isoformat()


class FindSentTest(ControlTest):
    def listing(self, *messages):
        self.tg.call = lambda tool, args, timeout=120: (
            {"results": list(messages)} if tool == "list_messages" else None
        )

    def test_our_recent_reply_to_the_task_is_found(self):
        self.listing(
            {"id": 91, "out": True, "reply_to": 7, "date": iso(20)},
            {"id": 90, "out": False, "reply_to": 7, "date": iso(5)},
        )
        self.assertEqual(self.svc.find_sent("grp", 7), [91])

    def test_someone_elses_reply_an_old_one_or_another_task_is_not(self):
        self.listing(
            {"id": 90, "out": False, "reply_to": 7, "date": iso(5)},  # not ours
            {
                "id": 91,
                "out": True,
                "reply_to": 7,
                "date": iso(900),
            },  # ours, but old: an earlier answer
            {"id": 92, "out": True, "reply_to": 8, "date": iso(5)},
        )  # ours, another task
        self.assertIsNone(self.svc.find_sent("grp", 7))

    def test_no_reply_target_or_a_failed_look_is_not_found(self):
        self.listing({"id": 91, "out": True, "reply_to": 7, "date": iso(5)})
        self.assertIsNone(self.svc.find_sent("grp", None))
        self.tg.call = mock.Mock(side_effect=McpError("boom"))
        self.assertIsNone(self.svc.find_sent("grp", 7))

    def test_a_message_without_a_readable_date_is_skipped(self):
        self.listing({"id": 91, "out": True, "reply_to": 7})
        self.assertIsNone(self.svc.find_sent("grp", 7))


class TimedOutSendTest(ControlTest):
    def setUp(self):
        super().setUp()
        self.sent = []

    def answer(self, in_chat):
        def send(chat, text, reply_to=None, photos=None):
            self.sent.append((chat, reply_to, bool(photos)))
            if len(self.sent) == 1:
                raise McpError("timeout waiting for tools/call")
            return [999]

        self.svc.send = send
        self.svc.find_sent = lambda chat, reply_to, window=240: [123] if in_chat else None
        with mock.patch.object(self.svc, "handwritten_pages", return_value=["p1.png"]):
            return self.svc.send_answer("grp", "# T\n\n## Javob\n\n5", reply_to=7, key=7)

    def test_a_delivered_answer_is_not_sent_again(self):
        self.assertEqual(self.answer(in_chat=True), [123])
        self.assertEqual(len(self.sent), 1)

    def test_an_answer_that_never_arrived_is_sent_without_the_pages(self):
        out = self.answer(in_chat=False)
        self.assertEqual(out, [999])
        self.assertGreaterEqual(len(self.sent), 2)  # the fallback, then the pages in a reply
        self.assertFalse(self.sent[1][2])  # the fallback carries no pages


class FailedConfirmationTest(ControlTest):
    def test_a_command_is_not_run_again_when_its_answer_cannot_be_sent(self):
        runs = []
        self.svc.cmd_solve_link = lambda arg: runs.append(arg) or "bajarildi"
        real = self.svc.send

        def send(chat, text, reply_to=None, photos=None):
            if "bajarildi" in text:
                raise McpError("[420 SLOWMODE_WAIT_5] Slowmode is enabled in this chat")
            return real(chat, text, reply_to=reply_to, photos=photos)

        self.svc.send = send
        self.say(".solve t.me/grp/55")
        self.assertEqual(runs, ["t.me/grp/55"])
        self.svc.cycle()  # later cycles do not run it again
        self.svc.cycle()
        self.assertEqual(len(runs), 1)


if __name__ == "__main__":
    unittest.main()
