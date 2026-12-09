"""Private chats (owner decision of 2026-11-09): only people outside the owner's contacts are read and
answered; contacts, bots and Telegram's service accounts never; the owner's own conversation is left alone."""

import tempfile
import time
import unittest
from datetime import datetime, timezone

from rawsql import raw

from tgsolver.modules.telegram.domain import dm_watch_policy
from tgsolver.service import Service

ME, STUDENT, FRIEND, BOT = 9, 501, 502, 503


def now(offset=0):
    return datetime.fromtimestamp(time.time() + offset, timezone.utc).isoformat()


class FakeTg:
    def __init__(self):
        self.inbox, self.calls, self.contacts = {}, [], f"Contact IDs: {FRIEND}, 0, 77, 0"

    def call(self, tool, args, timeout=120):
        self.calls.append((tool, args))
        if tool == "get_contact_ids":
            return self.contacts
        if tool == "list_chats":
            return {
                "results": [
                    {"chat_id": STUDENT, "type": "User", "username": "talaba"},
                    {"chat_id": FRIEND, "type": "User", "username": "dost"},
                    {"chat_id": BOT, "type": "User", "username": "tulporgobot"},
                    {"chat_id": 777000, "type": "User", "username": None},
                    {"chat_id": ME, "type": "User", "username": None},
                    {"chat_id": -100, "type": "Supergroup", "username": "grp"},
                ]
            }
        if tool == "list_messages":
            return {"results": list(reversed(self.inbox.get(str(args["chat_id"]), [])))}
        return {"sent": True, "message_id": 900}

    def close(self):
        pass

    def read(self):
        return [str(a["chat_id"]) for t, a in self.calls if t == "list_messages"]


class DMTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = {
            "data_dir": tmp.name,
            "mcp_server": "x",
            "drafts_chat": "me",
            "my_user_id": ME,
            "owner_ids": [],
            "chats": [],
            "live": True,
            "min_confidence": 0.5,
            "settle_seconds": 0,
            "max_attempts": 3,
            "max_age_minutes": 180,
            "watch_dms": True,
            "dm_scan_seconds": 0,
        }
        self.svc = Service(cfg)
        self.addCleanup(self.svc.store.db.close)
        self.svc.tg = FakeTg()
        self.n = 10

    def say(self, chat, sender, text, offset=0):
        self.n += 1
        self.svc.tg.inbox.setdefault(str(chat), []).append(
            {"id": self.n, "sender": f"U [id={sender}]", "date": now(offset), "text": text}
        )

    def batches(self):
        return [[r["id"] for r in b] for b in self.svc.store.ready_batches(0, now=time.time() + 60)]

    def test_only_strangers_are_read(self):
        self.svc.poll()
        read = set(self.svc.tg.read())
        self.assertIn(str(STUDENT), read)
        for other in (FRIEND, BOT, 777000, ME):
            self.assertNotIn(str(other), read)  # a contact's chat is not even fetched

    def test_a_student_message_is_answered(self):
        self.say(STUDENT, STUDENT, "shu masalani yechib bering")
        self.svc.poll()
        self.assertEqual(self.batches(), [[11]])

    def test_old_history_is_not_answered(self):
        self.say(STUDENT, STUDENT, "kecha yozganim", offset=-86400)
        self.svc.poll()
        self.assertEqual(self.batches(), [])

    def test_the_owner_talking_keeps_the_service_out(self):
        self.svc.poll()
        self.say(STUDENT, ME, "Salom, qanday yordam kerak?")
        self.svc.poll()
        self.say(STUDENT, STUDENT, "mana masala")
        self.svc.poll()
        self.assertEqual(self.batches(), [])

    def test_the_services_own_answer_does_not_count_as_the_owner_talking(self):
        self.svc.poll()
        self.say(STUDENT, ME, "javob")  # posted by the service
        self.svc.store.record_sent(str(STUDENT), [self.n], "reply", str(STUDENT), 1, [1], "javob")
        self.svc.poll()
        self.say(STUDENT, STUDENT, "yana bitta masala")
        self.svc.poll()
        self.assertEqual(self.batches(), [[self.n]])

    def test_an_empty_contact_list_reads_no_private_chat(self):
        self.svc.tg.contacts = "Contact IDs: "
        self.svc.poll()
        self.assertEqual([c for c in self.svc.tg.read() if c != "me"], [])

    def test_it_is_off_unless_the_config_turns_it_on(self):
        self.svc.dms.enabled = False
        self.svc.poll()
        self.assertNotIn(str(STUDENT), self.svc.tg.read())

    def test_personal_talk_is_not_even_stored(self):
        # owner decision of 2026-11-09 after an acquaintance outside the contacts was read
        self.say(STUDENT, STUDENT, "Salom aka, qalaysiz? Ertaga uchrashamizmi")
        self.say(STUDENT, ME, "Ha, soat 5 da")
        self.svc.poll()
        rows = raw(
            self.svc.store, "SELECT text FROM messages WHERE chat=?", (str(STUDENT),)
        ).fetchall()
        self.assertEqual([r[0] for r in rows], [""])  # only the owner's message, without its text
        self.assertEqual(self.batches(), [])

    def test_a_problem_still_gets_through(self):
        self.say(STUDENT, STUDENT, "Salom")
        self.say(STUDENT, STUDENT, "2x + 5 = 17 tenglamani yeching")
        self.svc.poll()
        self.assertEqual(self.batches(), [[self.n]])

    def test_what_counts_as_a_task(self):
        for text in (
            "shu masalani ishlab bering",
            "x^2 - 4 = 0",
            "3 + 5 * 2 = ?",
            "найдите производную",
            "sin x = 1/2",
            "15-variant javoblari",
        ):
            self.assertTrue(dm_watch_policy.looks_like_a_task(text, None), text)
        self.assertTrue(dm_watch_policy.looks_like_a_task("", "photo"))
        for text in (
            "Salom aka",
            "Ertaga soat 5 da",
            "Rahmat 😊",
            "qalaysiz, ishlar yaxshimi",
            "ok",
        ):
            self.assertFalse(dm_watch_policy.looks_like_a_task(text, None), text)

    def test_parse_ids(self):
        self.assertEqual(dm_watch_policy.parse_ids("Contact IDs: 1295, 0, 46438, 0"), {1295, 46438})


if __name__ == "__main__":
    unittest.main()
