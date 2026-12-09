"""DECISION-018: the group answer also goes to the private chat of the person who posted the task, as a cross-chat reply.
Nothing here talks to Telegram or a model (tests/wiring.py fakes)."""

import json
import unittest
from unittest import mock

from rawsql import raw

from tests.test_dms import STUDENT, DMTest
from tests.wiring import GROUP, HER, ME, Base, FakeTg
from tgsolver.modules.telegram.domain import dm_copy_policy
from tgsolver.modules.telegram.domain.mcp_protocol import McpError
from tgsolver.modules.telegram.infrastructure import dmcopy


class FailingTg(FakeTg):
    """A DM send (chat id = the asker) fails with `error`; everything else works."""

    def __init__(self, error):
        super().__init__()
        self.error = error

    def call(self, tool, args, timeout=120):
        if tool == "send_rich_message" and args.get("chat_id") == HER:
            with self.lock:
                self.calls.append((tool, args))
            raise McpError(self.error)
        return super().call(tool, args, timeout)


class Copy(Base):
    cfg_over = {"dm_copy": True}

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(dmcopy, "GAP_SECONDS", 0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_task(self, i=11, **kw):
        self.process(i, **kw)
        self.svc.dm_copy.shutdown()  # waits for the DM worker

    def dms(self):
        return [a for t, a in self.tg.calls if t == "send_rich_message" and a.get("chat_id") == HER]

    def group_sends(self):
        return [
            a for t, a in self.tg.calls if t == "send_rich_message" and a.get("chat_id") == GROUP
        ]

    def status(self):
        return [r[0] for r in raw(self.svc.store, "SELECT status FROM dm_out ORDER BY id")]

    def test_the_asker_gets_the_answer_as_a_cross_chat_reply(self):
        self.run_task()
        self.assertEqual(len(self.group_sends()), 1)
        dm = self.dms()
        self.assertEqual(len(dm), 1)
        self.assertEqual(dm[0]["reply_to"], 11)
        self.assertEqual(dm[0]["reply_chat_id"], GROUP)
        # the same rich message, no intro; the group's hashtag means nothing in a private chat
        self.assertEqual(
            dm[0]["text"], self.group_sends()[0]["text"].replace(chr(10) * 2 + "\\#yechimlar", "")
        )
        self.assertEqual(self.status(), ["sent"])
        self.assertTrue(self.svc.store.dm_delivered(GROUP, 11, HER))

    def test_the_group_reply_stays_a_plain_reply(self):
        self.run_task()
        self.assertNotIn("reply_chat_id", self.group_sends()[0])

    def test_off_by_default(self):
        self.svc.cfg["dm_copy"] = False
        self.run_task()
        self.assertEqual(self.dms(), [])
        self.assertEqual(self.status(), [])

    def test_a_forced_owner_command_is_not_copied(self):
        self.run_task(forced=True)
        self.assertEqual(self.dms(), [])

    def test_an_opted_out_person_gets_nothing(self):
        self.svc.store.dm_optout_add(HER, "asked", "stop")
        self.run_task()
        self.assertEqual(self.dms(), [])
        self.assertEqual(len(self.group_sends()), 1)  # the group answer is unaffected

    def test_the_owner_is_not_copied(self):
        self.svc.owners.add(HER)
        self.run_task()
        self.assertEqual(self.dms(), [])

    def test_the_requester_gets_the_copy_not_the_author_of_a_photo_they_pointed_at(self):
        # a member (HER) asks us to solve ANOTHER member's message 5: our group reply answers HER message (11), so
        # she is the recipient; the author of message 5 did not ask us and is not written to
        self.add(5, sender=9, text="2+2 ni hisoblab bering")
        self.add(11, sender=HER, text="shu misolni yeching")
        raw(self.svc.store, "UPDATE messages SET reply_to=5 WHERE id=11")
        self.svc.process(self.svc.store.rows(GROUP, [11]))
        self.svc.dm_copy.shutdown()
        others = [
            a["chat_id"]
            for t, a in self.tg.calls
            if t == "send_rich_message" and a.get("chat_id") != GROUP
        ]
        self.assertEqual(others, [HER])

    def test_the_same_task_is_not_copied_twice(self):
        self.run_task()
        self.svc.dm_copy.queue(GROUP, 11, "x", {}, [1], HER)
        self.svc.dm_copy.shutdown()
        self.assertEqual(len(self.dms()), 1)

    def test_a_failed_copy_never_changes_the_group_outcome(self):
        self.svc.tg = self.tg = FailingTg("USER_PRIVACY_RESTRICTED")
        self.run_task()
        self.assertEqual(self.job()[0], "replied")
        self.assertEqual(self.status(), ["refused"])

    def test_privacy_refusal_is_remembered_and_not_retried(self):
        self.svc.tg = self.tg = FailingTg("USER_PRIVACY_RESTRICTED")
        self.run_task(11)
        self.run_task(12)
        self.assertEqual(len(self.dms()), 1)  # the second task never tried again
        self.assertTrue(self.svc.store.dm_optout_has(HER))

    def test_a_person_who_blocked_us_is_never_tried_again(self):
        self.svc.tg = self.tg = FailingTg("USER_IS_BLOCKED")
        self.run_task()
        row = raw(self.svc.store, "SELECT reason FROM dm_optout WHERE user_id=?", (HER,)).fetchone()
        self.assertEqual(row[0], "blocked_us")

    def test_flood_pauses_the_copies_and_alerts_the_owner(self):
        self.svc.tg = self.tg = FailingTg("PEER_FLOOD: too many requests")
        self.run_task(11)
        self.assertEqual(self.status(), ["flood"])
        self.assertGreater(self.svc.dm_copy.pause_until(), 0)
        alerts = [
            a
            for t, a in self.tg.calls
            if t == "send_rich_message" and a.get("chat_id") == self.svc.me
        ]
        self.assertTrue(any("to'xtatildi" in a["text"] for a in alerts))
        self.svc.tg.error = "never"
        self.tg.calls.clear()
        self.run_task(12)  # paused: no DM attempt, the group still gets its answer
        self.assertEqual(self.dms(), [])
        self.assertEqual(len(self.group_sends()), 1)

    def test_a_timeout_is_not_retried(self):
        self.svc.tg = self.tg = FailingTg("timed out after 120 s")
        self.run_task()
        self.assertEqual(len(self.dms()), 1)  # one attempt only: it may have been delivered
        self.assertEqual(self.status(), ["error"])
        self.assertFalse(
            self.svc.store.dm_optout_has(HER)
        )  # a timeout says nothing about the person

    def test_many_refusals_pause(self):
        store = self.svc.store
        for i in range(10):
            store.dm_record(GROUP, i, 100 + i, [], [], "refused" if i % 2 == 0 else "sent")
        self.svc.dm_copy.check_refusals()
        self.assertGreater(self.svc.dm_copy.pause_until(), 0)

    def test_few_refusals_do_not_pause(self):
        store = self.svc.store
        for i in range(10):
            store.dm_record(GROUP, i, 100 + i, [], [], "refused" if i < 2 else "sent")
        self.svc.dm_copy.check_refusals()
        self.assertEqual(self.svc.dm_copy.pause_until(), 0.0)

    def test_paused_service_sends_no_copy(self):
        self.svc.rt.paused = True
        ok, why = self.svc.dm_copy.eligible(GROUP, 11, HER)
        self.assertFalse(ok)


class OptOutInDms(DMTest):
    """A person we sent a copy to writes "stop" in the private chat: remembered, never written to again."""

    def test_stop_from_a_person_we_wrote_to_is_remembered(self):
        self.svc.store.dm_record("grp", 11, STUDENT, [1], [2], "sent")
        self.say(STUDENT, STUDENT, "stop")
        self.svc.poll()
        self.assertTrue(self.svc.store.dm_optout_has(STUDENT))
        rows = raw(
            self.svc.store, "SELECT text FROM messages WHERE chat=?", (str(STUDENT),)
        ).fetchall()
        self.assertEqual(rows, [])  # the message itself is not stored or answered
        self.assertEqual(self.batches(), [])

    def test_stop_from_someone_we_never_wrote_to_is_not_an_opt_out(self):
        self.say(STUDENT, STUDENT, "stop")
        self.svc.poll()
        self.assertFalse(self.svc.store.dm_optout_has(STUDENT))

    def test_thanks_is_not_an_opt_out(self):
        self.svc.store.dm_record("grp", 11, STUDENT, [1], [2], "sent")
        self.say(STUDENT, STUDENT, "rahmat katta")
        self.svc.poll()
        self.assertFalse(self.svc.store.dm_optout_has(STUDENT))

    def test_a_task_after_a_copy_is_still_answered(self):
        self.svc.store.dm_record("grp", 11, STUDENT, [1], [2], "sent")
        self.say(STUDENT, STUDENT, "2x + 5 = 17 tenglamani yeching")
        self.svc.poll()
        self.assertEqual(self.batches(), [[self.n]])
        self.assertFalse(self.svc.store.dm_optout_has(STUDENT))


class Words(unittest.TestCase):
    def test_opt_out_phrases(self):
        for text in (
            "stop",
            "Stop!",
            "To'xtating",
            "toxtat iltimos",
            "yozmang menga",
            "menga yozmang",
            "bezovta qilmang",
            "Хватит",
            "не пиши мне",
            "стоп",
            "kerak emas",
            "unsubscribe",
        ):
            self.assertTrue(dm_copy_policy.is_opt_out(text), text)

    def test_ordinary_replies_are_not(self):
        for text in (
            "rahmat",
            "Rahmat katta!",
            "yozma ish qanday bo'ladi",
            "bu qadam qanday chiqdi?",
            "👍",
            "",
            "a" * 80 + " stop " + "b" * 20,  # long: a question, not an opt-out
            "2x+3=11 ni yechib bering",
        ):
            self.assertFalse(dm_copy_policy.is_opt_out(text), text)

    def test_error_classes(self):
        c = dm_copy_policy.classify_error
        self.assertEqual(c("400 PEER_FLOOD"), "flood")
        self.assertEqual(c("FLOOD_WAIT_600"), "flood")
        self.assertEqual(c("USER_IS_BLOCKED"), "blocked")
        self.assertEqual(c("USER_PRIVACY_RESTRICTED"), "refused")
        self.assertEqual(c("PEER_ID_INVALID"), "refused")
        self.assertEqual(c("timed out after 120 s"), "unknown")
        self.assertEqual(c(""), "unknown")


if __name__ == "__main__":
    unittest.main()
