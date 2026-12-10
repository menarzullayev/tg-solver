import json
from pathlib import Path
import tempfile
import unittest
from datetime import datetime, timezone

from rawsql import raw
from tgsolver.modules.telegram.infrastructure import control
from tgsolver.service import Service
from tgsolver.modules.telegram.domain import control_policy

ME, ASKER, OTHER, ME2 = 9, 5, 6, 10


class FakeTg:
    def __init__(self):
        self.calls, self.inbox, self.known, self.next_id = [], {}, {"grp", "newgrp"}, 9000

    delete_answer = None

    def call(self, tool, args, timeout=120):
        self.calls.append((tool, args))
        if tool == "list_messages":
            if args["chat_id"] not in self.known | {"me"}:
                return "An error occurred: chat not found."
            return {
                "results": self.inbox.get(
                    args["chat_id"],
                    [
                        {
                            "id": 1,
                            "sender": "X [id=77]",
                            "date": datetime.now(timezone.utc).isoformat(),
                            "text": "tarix",
                        }
                    ],
                )
            }
        if tool == "send_rich_message":
            self.next_id += 1
            return {"sent": True, "message_id": self.next_id, "photos": len(args["photos"])}
        if tool == "delete_message":
            return self.delete_answer or f"Message {args['message_id']} deleted."
        if tool in ("send_file", "send_album"):
            return "Album sent to chat." if tool == "send_album" else "File sent to chat."
        raise AssertionError(tool)

    def close(self):
        pass

    def sent(self, chat=None):
        return [
            a
            for t, a in self.calls
            if t == "send_rich_message" and (chat is None or a["chat_id"] == chat)
        ]

    def deleted(self):
        return [(a["chat_id"], a["message_id"]) for t, a in self.calls if t == "delete_message"]


class ParseTest(unittest.TestCase):
    def test_known_commands(self):
        self.assertEqual(control_policy.parse_command(".status"), ("status", ""))
        self.assertEqual(control_policy.parse_command("  .LIVE off  grp "), ("live", "off  grp"))
        self.assertEqual(
            control_policy.parse_command(".fix javobni\nkasrda yoz"), ("fix", "javobni\nkasrda yoz")
        )
        self.assertEqual(len(control_policy.parse_command(".solve " + "x" * 900)[1]), 500)

    def test_unknown_or_ordinary_text_is_not_a_command(self):
        for text in (
            "",
            None,
            "status",
            ".statt",
            ".statuss",
            ".retry",
            "a .pause",
            "... kutaman",
            ".5 ball",
            "./x",
        ):
            with self.subTest(text=text):
                self.assertIsNone(control_policy.parse_command(text))

    def test_chat_name(self):
        for name in ("@Grp_1", "t.me/Grp_1", "https://t.me/Grp_1/55", "Grp_1"):
            self.assertEqual(control.chat_name(name), "Grp_1")
        for name in ("", "ab", "https://t.me/+AbCdEf123", "two words", "1abc", None):
            self.assertIsNone(control.chat_name(name))


class ControlTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.cfg = {
            "data_dir": self.dir.name,
            "mcp_server": "x",
            "drafts_chat": "me",
            "my_user_id": ME,
            "owner_ids": [ME2],
            "chats": ["grp"],
            "live": True,
            "min_confidence": 0.5,
            "settle_seconds": 0,
            "max_attempts": 3,
            "max_age_minutes": 180,
        }
        self.svc = self.service()
        self.n = 100
        self.svc.cycle()  # first run: history only

    def service(self):
        svc = Service(self.cfg)
        self.addCleanup(svc.store.db.close)
        svc.tg = getattr(self, "tg", None) or FakeTg()
        self.tg = svc.tg
        self.processed = []

        def process(batch, **kw):  # stands in for the pipeline: note the call, close the request
            ids = [r["id"] for r in batch]
            self.processed.append((ids, kw))
            svc.store.finish(batch[0]["chat"], batch[0]["sender_id"], ids, "replied")

        svc.process = process
        return svc

    def msg(self, chat, sender, text, **kw):
        self.n += 1
        m = {
            "id": self.n,
            "sender": f"U (@u{sender}) [id={sender}]",
            "date": datetime.now(timezone.utc).isoformat(),
            "text": text,
            **kw,
        }
        self.tg.inbox[chat] = [m]
        return self.n

    def say(self, text, chat="me", sender=ME, **kw):
        """The owner (or someone else) writes; returns the text of the service's answer in Saved Messages."""
        before = len(self.tg.sent("me"))
        mid = self.msg(chat, sender, text, **kw)
        self.svc.cycle()
        self.tg.inbox.pop(chat, None)
        new = self.tg.sent("me")[before:]
        return (new[-1]["text"] if new else None), mid

    # ---------- pause / resume ----------
    def test_pause_holds_requests_and_resume_releases_them(self):
        self.assertIn("To'xtatildi", self.say(".pause")[0])
        self.say("masala", chat="grp", sender=ASKER)
        self.assertEqual(self.processed, [])  # seen, remembered, not solved
        self.assertIn("Navbatda 1 ta", self.say(".resume")[0])
        self.svc.cycle()
        self.assertEqual(len(self.processed), 1)

    def test_pause_survives_a_restart(self):
        self.say(".pause")
        self.svc.store.db.close()
        self.assertTrue(self.service().rt.paused)

    def test_commands_still_run_while_paused(self):
        self.say(".pause")
        self.assertIn("pauzada", self.say(".status")[0])

    # ---------- who and where ----------
    def test_management_command_from_someone_else_or_in_a_group_is_ignored(self):
        self.say(".pause", chat="grp", sender=OTHER)  # a stranger in the group: just a message
        self.say(".pause", chat="grp", sender=ME)  # the owner, but in the wrong place
        self.assertFalse(self.svc.rt.paused)
        self.assertEqual(self.tg.deleted(), [])  # and it is not deleted either

    def test_the_owners_second_account_can_command_in_the_group(self):
        rid = self.reply_from_service()
        _, cmd = self.say(".fix shart xato o'qilgan", chat="grp", sender=ME2, reply_to=rid)
        ((ids, kw),) = self.processed
        self.assertIn("shart xato o'qilgan", kw["owner_note"])
        self.assertIn(("grp", cmd), self.tg.deleted())
        self.processed.clear()
        self.say(".fix boshqa", chat="grp", sender=OTHER, reply_to=rid)  # a stranger still cannot:
        self.assertFalse(
            any(kw.get("forced") for _, kw in self.processed)
        )  # just an ordinary message
        self.assertIn("O'zingizni", self.say(f".block {ME2}")[0])  # nor can an owner be blocked

    def test_unknown_command_gets_no_answer(self):
        self.assertIsNone(self.say(".statt")[0])
        self.assertIsNone(self.say(".bugun nima gap")[0])
        self.assertIn("buyruqlari", self.say(".help")[0])

    # ---------- settings ----------
    def test_live_off_globally_and_per_group(self):
        self.assertIn("Qoralama rejimi", self.say(".live off")[0])
        self.assertFalse(self.svc.rt.is_live("grp"))
        self.say(".live on")
        self.assertIn("grp: qoralama", self.say(".live off @grp")[0])
        self.assertFalse(self.svc.rt.is_live("grp"))
        self.assertTrue(self.svc.rt.live)
        self.assertIn("kuzatuvda yo'q", self.say(".live off nosuchgroup")[0])
        self.assertIn("Yozilishi", self.say(".live maybe")[0])

    def test_conf_accepts_only_zero_to_one(self):
        self.assertIn("0.7", self.say(".conf 0,7")[0])
        self.assertEqual(self.svc.rt.min_confidence, 0.7)
        for bad in ("1.5", "-0.1", "yuqori"):
            self.assertIn("0 dan 1 gacha", self.say(f".conf {bad}")[0])
        self.assertEqual(self.svc.rt.min_confidence, 0.7)
        self.assertIn("0.7", self.say(".conf")[0])

    def test_a_group_added_again_leaves_what_was_written_while_away(self):
        """Case Milliy_Sertifikat_BMBA 2026-11-08: added again after .del, the two days in between
        became 92 requests (closed as stale only because they were old)."""
        self.say(".add newgrp")
        self.svc.cycle()  # its history is remembered
        self.say(".del newgrp")
        self.n += 1
        away = self.n
        an_hour_ago = datetime.fromtimestamp(
            datetime.now().timestamp() - 3600, timezone.utc
        ).isoformat()
        self.tg.inbox["newgrp"] = [
            {"id": away, "sender": f"U [id={ASKER}]", "date": an_hour_ago, "text": "2+2 ni yeching"}
        ]
        self.assertIn("qo'shildi", self.say(".add newgrp")[0])
        self.svc.cycle()
        self.assertEqual(self.processed, [])
        self.assertEqual(
            raw(
                self.svc.store, "select count(*) from jobs where msg_ids=?", (str(away),)
            ).fetchone()[0],
            0,
        )
        self.assertEqual(len(self.svc.store.rows("newgrp", [away])), 1)  # kept as context
        self.say("3+3 ni yeching", chat="newgrp", sender=ASKER)  # written after .add: answered
        self.assertEqual(len(self.processed), 1)

    def test_add_puts_the_group_in_the_watch_folder(self):
        self.svc.cfg["watch_folder"] = "Ilm-fan"
        placed = []
        orig = control.folders.place
        control.folders.place = lambda tg, chat, title: (
            placed.append((chat, title)) or "Folder: Ilm-fan, -Group"
        )
        self.addCleanup(setattr, control.folders, "place", orig)
        answer = self.say(".add newgrp")[0]
        self.assertEqual(placed, [("newgrp", "Ilm-fan")])
        self.assertIn("Folder: Ilm-fan, -Group", answer)

    def test_a_failing_folder_step_still_leaves_the_group_watched(self):
        self.svc.cfg["watch_folder"] = "Ilm-fan"
        orig = control.folders.place

        def boom(*a):
            raise RuntimeError("server closed the connection")

        control.folders.place = boom
        self.addCleanup(setattr, control.folders, "place", orig)
        answer = self.say(".add newgrp")[0]
        self.assertIn("qo'shildi", answer)
        self.assertIn("Folder: bajarilmadi (server closed", answer)
        self.assertIn("newgrp", self.svc.rt.chats)

    def test_add_list_del(self):
        self.assertIn("qo'shildi (jonli)", self.say(".add https://t.me/newgrp")[0])
        self.assertIn("allaqachon", self.say(".add @NEWGRP")[0])
        self.assertIn("topilmadi", self.say(".add ghostgroup")[0])
        self.assertIn("Yozilishi", self.say(".add https://t.me/+invite123")[0])
        listing = self.say(".list")[0]
        self.assertIn("`grp`", listing)
        self.assertIn("`newgrp`", listing)
        self.assertEqual(self.processed, [])  # the new group's history was not answered
        self.assertIn("olindi", self.say(".del newgrp")[0])
        self.assertNotIn("newgrp", self.svc.rt.chats)
        self.assertIn("kuzatuvda yo'q", self.say(".del newgrp")[0])
        self.assertEqual(self.tg.deleted(), [])  # .del removes nothing from Telegram

    def test_block_stops_automatic_answers_for_that_person_only(self):
        self.say("salom", chat="grp", sender=ASKER)
        self.processed.clear()
        self.assertIn("endi avtomatik javob berilmaydi", self.say(f".block @u{ASKER}")[0])
        self.say("masala 1", chat="grp", sender=ASKER)
        self.say("masala 2", chat="grp", sender=OTHER)
        self.assertEqual(len(self.processed), 1)
        self.assertIn("O'zingizni", self.say(f".block {ME}")[0])
        self.assertIn("topilmadi", self.say(".block @nobody")[0])
        self.assertIn("blokdan chiqarildi", self.say(f".unblock @u{ASKER}")[0])
        self.say("masala 3", chat="grp", sender=ASKER)
        self.assertEqual(len(self.processed), 2)

    def test_status_counts_outcomes(self):
        self.svc.store.finish("grp", ASKER, [1], "replied")
        self.svc.store.finish("grp", ASKER, [2], "draft", "ishonch past: 0.4 (chegara 0.5)")
        self.svc.store.finish("grp", OTHER, [3], "ignored")
        status = self.say(".status")[0]
        self.assertIn("1 javob, 1 qoralama, 1 e'tiborsiz, 0 xato", status)

    def stat_messages(self, chat):
        return [
            a
            for t, a in self.tg.calls
            if a.get("chat_id") == chat
            and (t in ("send_file", "send_album") or "statistikasi" in a.get("text", ""))
        ]

    def test_stat_in_saved_messages_sends_the_full_statistics_with_pictures(self):
        # owner decision of 2026-11-09: `.stat` and `.stats` are one command
        self.svc.store.finish("grp", ASKER, [2], "draft", "ishonch past: 0.4 (chegara 0.5)")
        for cmd, period in (
            (".stat", "boshidan"),
            (".stats 7", "oxirgi 7 kun"),
            (".stat bugun", "bugun"),
        ):
            text = self.say(cmd)[0]
            self.assertIn(f"tg-solver statistikasi — {period}", text)
            self.assertIn("ishonch past 1", text)
        sent = self.tg.sent("me")[-1]
        self.assertGreaterEqual(len(sent["photos"]), 1)  # the table of groups at least
        self.assertIn("Yozilishi", self.say(".stat ko'p")[0])

    def test_stat_in_a_group_posts_the_full_statistics_there(self):
        self.say(".stat", chat="grp")
        posted = self.stat_messages("grp")
        self.assertEqual(len(posted), 1)
        self.assertIn("tg-solver statistikasi", posted[0]["text"])
        self.assertIn(("grp", self.n), self.tg.deleted())  # the command itself is removed
        self.assertEqual(self.processed, [])

    def test_stat_from_someone_else_is_ordinary_text(self):
        self.say(".stat", chat="grp", sender=ASKER)
        self.assertEqual(self.stat_messages("grp"), [])
        self.assertEqual(self.tg.deleted(), [])

    def test_a_page_only_group_gets_the_pictures_with_the_text_as_caption(self):
        self.svc.cfg["pages_only"] = ["grp"]
        self.say(".stat", chat="grp")
        posted = self.stat_messages("grp")
        self.assertEqual(len(posted), 1)
        self.assertIn("tg-solver statistikasi", posted[0]["caption"])
        self.assertFalse(
            [a for t, a in self.tg.calls if t == "send_rich_message" and a["chat_id"] == "grp"]
        )

    # ---------- commands about one message ----------
    def reply_from_service(self, text="# Javob\n\n$x=1$"):
        self.svc.store.add(
            "grp",
            {
                "id": 50,
                "sender": f"A [id={ASKER}]",
                "text": "masala",
                "date": datetime.now(timezone.utc).isoformat(),
            },
            ME,
            status="done",
        )
        self.svc.store.record_sent("grp", [700], "reply", "grp", 50, [50], text)
        return 700

    def test_undo_deletes_only_the_services_own_reply(self):
        rid = self.reply_from_service()
        _, cmd = self.say(".undo", chat="grp", reply_to=rid)
        self.assertEqual(sorted(self.tg.deleted()), sorted([("grp", rid), ("grp", cmd)]))
        self.assertEqual(self.svc.store.sent("grp", rid, "reply"), [])

    def test_a_failed_undo_keeps_the_answer_as_posted(self):
        for n, answer in enumerate(
            (
                "Rate limit exceeded (FloodWait): Telegram requires waiting 30 seconds before "
                "repeating this operation. Do NOT retry immediately (code: MSG-ERR-617).",
                "Message 700 is not in chat grp; nothing was deleted.",
                "An error occurred (code: MSG-ERR-617).",
                {"ok": False, "error": {"message": "lost"}},
            )
        ):
            with self.subTest(answer=answer):
                rid = self.reply_from_service()
                self.tg.delete_answer = answer
                self.say(".undo", chat="grp", reply_to=rid)
                self.assertTrue(self.svc.store.sent("grp", rid, "reply"), n)

    def test_the_owner_is_told_when_undo_gives_up(self):
        rid = self.reply_from_service()
        self.tg.delete_answer = f"Message {rid} is not in chat grp; nothing was deleted."
        _, cmd = self.say(".undo", chat="grp", reply_to=rid)
        for _ in range(3):
            self.svc.cycle()
        notices = [a["text"] for a in self.tg.sent("me") if f"t.me/grp/{cmd}" in a["text"]]
        self.assertEqual(len(notices), 1)
        self.assertIn("nothing was deleted", notices[0])
        self.assertTrue(self.svc.store.sent("grp", rid, "reply"))

    def test_undo_on_someone_elses_message_deletes_nothing_but_the_command(self):
        answer, cmd = self.say(".undo", chat="grp", reply_to=50)
        self.assertEqual(self.tg.deleted(), [("grp", cmd)])
        self.assertIn("faqat tizim yuborgan javobga", answer)

    def test_fix_reruns_the_request_with_the_remark(self):
        rid = self.reply_from_service()
        self.say(".fix javobni kasrda yoz", chat="grp", reply_to=rid)
        ((ids, kw),) = self.processed
        self.assertEqual((ids, kw["forced"], kw["target_id"]), ([50], True, 50))
        self.assertIn("javobni kasrda yoz", kw["owner_note"])
        self.assertIn("<earlier_reply>\n# Javob", kw["owner_note"])

    def test_fix_needs_a_remark_and_the_services_own_reply(self):
        rid = self.reply_from_service()
        self.assertIn("nimani tuzatish", self.say(".fix", chat="grp", reply_to=rid)[0])
        self.assertIn(
            "faqat tizim yuborgan javobga", self.say(".fix xato", chat="grp", reply_to=50)[0]
        )
        self.assertEqual(self.processed, [])

    def draft(self):
        self.svc.store.add(
            "grp",
            {
                "id": 60,
                "sender": f"A [id={ASKER}]",
                "text": "masala",
                "date": datetime.now(timezone.utc).isoformat(),
            },
            ME,
            status="done",
        )
        self.svc.draft("grp", 60, "ishonch past", "# Javob\n\n$x=2$", batch_ids=[60])
        return self.tg.next_id

    def test_send_posts_the_draft_as_it_is(self):
        did = self.draft()
        answer, _ = self.say(".send", reply_to=did)
        post = self.tg.sent("grp")[-1]
        self.assertEqual(post["reply_to"], 60)
        self.assertTrue(post["text"].startswith("# Javob\n\n$x=2$"))  # no "Qoralama" header
        self.assertIn(
            "#yechimlar", post["text"]
        )  # "grp" is not in links_ok: the hashtag alone (DECISION-021)
        self.assertNotIn("t.me/", post["text"])
        self.assertIn("t.me/grp/60", answer)
        self.assertTrue(
            self.svc.store.sent("grp", self.tg.next_id - 1, "reply")
        )  # so .fix/.undo work on it

    def test_send_with_a_remark_goes_through_the_checks_again(self):
        did = self.draft()
        self.say(".send javobni soddalashtir", reply_to=did)
        ((ids, kw),) = self.processed
        self.assertEqual((ids, kw["target_id"]), ([60], 60))
        self.assertIn("javobni soddalashtir", kw["owner_note"])
        self.assertEqual(self.tg.sent("grp"), [])  # nothing went out unchecked

    def test_send_needs_a_draft(self):
        self.assertIn("qoralama xabariga reply", self.say(".send")[0])
        self.assertIn("qoralama xabariga reply", self.say(".send", reply_to=12345)[0])
        self.assertEqual(self.tg.sent("grp"), [])


if __name__ == "__main__":
    unittest.main()


class WatchListSourceTest(unittest.TestCase):
    """Decision of 2026-11-09: the watched groups live in runtime.json; config.json "chats" only seeds a
    first start and is kept empty, so a stale list there (4 old groups) can never come back."""

    def test_config_ships_no_watch_list(self):
        cfg = json.loads(
            (Path(__file__).resolve().parent.parent / "config.json").read_text(encoding="utf-8")
        )
        self.assertEqual(cfg["chats"], [])

    def test_an_existing_runtime_file_wins_over_config(self):
        from tgsolver.modules.telegram.infrastructure.control import Runtime

        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "runtime.json"
            Runtime(path, {"chats": ["a_group"]}).save()
            self.assertEqual(list(Runtime(path, {"chats": ["stale_one"]}).chats), ["a_group"])

    def test_a_first_start_without_a_list_watches_nothing(self):
        from tgsolver.modules.telegram.infrastructure.control import Runtime

        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(Runtime(Path(d) / "runtime.json", {"chats": []}).chats, {})
