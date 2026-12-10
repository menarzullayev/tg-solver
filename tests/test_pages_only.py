"""Some guard bots remove rich answers at once (decision of 2026-11-05: matematika_chat5, icc_kimyo_guruh).
There the answer goes out as an album of handwritten pages, with no rich message at all."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tgsolver.modules.telegram.domain.disclosure import NOTES, REACTION_ASK
from tgsolver.modules.telegram.domain.mcp_protocol import McpError
from tgsolver.modules.telegram.infrastructure import outbox
from tgsolver.service import Service

ROOT = Path(__file__).resolve().parent.parent
GUARDED, OTHER, ME = "guarded", "other", 1808327630
FAILED = "An error occurred (code: MSG-ERR-617)."


class FakeTg:
    def __init__(self, album_reply="Album sent to chat with 2 files."):
        self.calls, self.next_id, self.posted, self.album_reply = [], 900, [], album_reply

    def call(self, tool, args, timeout=120):
        self.calls.append((tool, args))
        if tool == "list_messages":
            return {
                "results": [{"id": i, "sender": f"Me [id={ME}]"} for i in self.posted]
                + [{"id": 5, "sender": "Zebo [id=7]"}]
            }
        count = len(args.get("file_paths", [1]))
        ids = list(range(self.next_id, self.next_id + count))
        self.next_id += count
        if tool == "send_rich_message":
            self.posted += ids
            return {
                "sent": True,
                "message_id": ids[0],
                "photos": len(args.get("photos", [])),
                "blocks": [],
            }
        if self.album_reply.startswith(("Album sent", "File sent")):
            self.posted += ids
        return (
            self.album_reply if tool == "send_album" else self.album_reply.replace("Album", "File")
        )

    def close(self):
        pass

    def sends(self):
        return [t for t, _ in self.calls if t != "list_messages"]


class PagesOnlyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        cfg.update(
            data_dir=tmp.name,
            mirror=[],
            handwrite=True,
            my_user_id=ME,
            pages_only=[GUARDED],
            send_gap_seconds={},
            combine_pages=False,  # the fake pages are not pictures; tiling is tested apart
            reaction_ask=True,
        )  # DECISION-014: off by default, the mechanism stays tested
        self.svc = Service(cfg)
        self.addCleanup(self.svc.store.db.close)
        self.svc.tg = FakeTg()
        self.page = lambda n: [Path(tmp.name) / f"p{i}.png" for i in range(n)]
        for p in self.page(23):
            p.write_bytes(b"x")

    def answer(self, chat, pages):
        with mock.patch.object(self.svc, "handwritten_pages", return_value=self.page(pages)):
            return self.svc.send_answer(chat, "# Javob\n\n$2+2=4$", reply_to=11, key=11)

    def test_a_guarded_group_gets_an_album_replying_to_the_task(self):
        sent = self.answer(GUARDED, 2)
        self.assertEqual(self.svc.tg.sends(), ["send_album"])
        args = self.svc.tg.calls[1][1]
        self.assertEqual((args["topic_id"], len(args["file_paths"])), (11, 2))
        self.assertEqual(sent, [900, 901])

    def test_the_ai_note_is_the_caption_of_the_album(self):
        # owner decision of 2026-11-08: readable in the chat without opening the pages
        self.answer(GUARDED, 2)
        self.assertEqual(
            self.svc.tg.calls[1][1]["caption"], NOTES["uz"] + "\n\n" + REACTION_ASK["uz"]
        )

    def test_the_reaction_ask_can_be_switched_off(self):
        self.svc.cfg["reaction_ask"] = False
        self.answer(GUARDED, 2)
        self.assertEqual(self.svc.tg.calls[1][1]["caption"], NOTES["uz"])

    def test_the_note_follows_the_language_of_the_answer(self):
        with mock.patch.object(self.svc, "handwritten_pages", return_value=self.page(2)):
            self.svc.send_answer(
                GUARDED, "# Задача\n\n**Условие.** $2+2$\n\n## Ответ\n\n$4$", reply_to=11, key=11
            )
        self.assertEqual(
            self.svc.tg.calls[1][1]["caption"], NOTES["ru"] + "\n\n" + REACTION_ASK["ru"]
        )

    def test_no_caption_when_the_note_is_switched_off(self):
        self.svc.cfg["ai_note"] = False
        self.answer(GUARDED, 2)
        self.assertNotIn("caption", self.svc.tg.calls[1][1])

    def test_one_page_is_a_file(self):
        self.answer(GUARDED, 1)
        self.assertEqual(self.svc.tg.sends(), ["send_file"])
        self.assertEqual(
            self.svc.tg.calls[1][1]["caption"], NOTES["uz"] + "\n\n" + REACTION_ASK["uz"]
        )

    def test_many_pages_are_split_in_albums_of_ten(self):
        sent = self.answer(GUARDED, 23)
        self.assertEqual(self.svc.tg.sends(), ["send_album", "send_album", "send_album"])
        self.assertEqual(len(sent), 23)
        albums = [a for t, a in self.svc.tg.calls if t == "send_album"]
        self.assertEqual(
            [a.get("caption") for a in albums],
            [NOTES["uz"] + "\n\n" + REACTION_ASK["uz"], None, None],
        )  # once, not per album

    def test_no_pages_means_nothing_is_sent_rich(self):
        with self.assertRaises(McpError):
            self.answer(GUARDED, 0)
        self.assertEqual(self.svc.tg.sends(), [])

    def test_a_refused_album_is_an_error_not_a_silent_success(self):
        self.svc.tg = FakeTg("Failed: not allowed")
        with self.assertRaises(McpError):
            self.answer(GUARDED, 2)

    def listings(self, *answers):
        """The answers of list_messages in order; None is the real one."""
        real, answers = self.svc.tg.call, iter(answers)

        def call(tool, args, timeout=120):
            answer = next(answers) if tool == "list_messages" else None
            got = real(tool, args, timeout)
            return got if answer is None else answer

        self.svc.tg.call = call
        patcher = mock.patch.object(outbox, "READ_BACK_WAITS", (0, 0, 0))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_failed_reading_after_the_post_is_tried_again(self):
        self.listings(None, FAILED, None)
        self.assertEqual(self.answer(GUARDED, 2), [900, 901])
        self.assertEqual(self.svc.tg.sends(), ["send_album"])

    def test_posted_pages_whose_ids_stay_unknown_are_no_error(self):
        self.listings(None, FAILED, FAILED, FAILED)
        self.assertEqual(self.answer(GUARDED, 2), [])  # an error would post them a second time
        self.assertEqual(self.svc.tg.sends(), ["send_album"])

    def test_a_failed_reading_before_the_post_posts_nothing(self):
        self.listings(FAILED)
        with self.assertRaises(McpError):
            self.answer(GUARDED, 2)
        self.assertEqual(self.svc.tg.sends(), [])

    def test_a_later_album_that_fails_does_not_repeat_the_first(self):
        real, albums = self.svc.tg.call, []

        def call(tool, args, timeout=120):
            if tool == "send_album":
                albums.append(args)
                if len(albums) == 2:
                    return FAILED
            return real(tool, args, timeout)

        self.svc.tg.call = call
        self.assertEqual(len(self.answer(GUARDED, 23)), 10)  # the first album, recorded
        self.assertEqual(len(albums), 2)

    def test_an_album_that_arrived_although_the_call_timed_out_is_kept(self):
        real = self.svc.tg.call

        def call(tool, args, timeout=120):
            got = real(tool, args, timeout)
            if tool == "send_album":
                raise McpError("timeout waiting for tools/call")
            return got

        self.svc.tg.call = call
        self.assertEqual(self.answer(GUARDED, 2), [900, 901])

    def test_an_album_that_did_not_arrive_is_an_error(self):
        real = self.svc.tg.call

        def call(tool, args, timeout=120):
            if tool == "send_album":
                raise McpError("timeout waiting for tools/call")
            return real(tool, args, timeout)

        self.svc.tg.call = call
        with self.assertRaises(McpError):
            self.answer(GUARDED, 2)

    def test_pages_with_raw_latex_are_not_sent(self):
        """Pages are all the reader gets there; a formula drawn as plain text stops the send (2026-11-08)."""
        from tgsolver.service import UnrenderedPagesError

        def render(*a, **k):
            self.svc.last_fallbacks = [r"\weird{x}"]
            return self.page(2)

        with mock.patch.object(self.svc, "handwritten_pages", side_effect=render):
            with self.assertRaises(UnrenderedPagesError):
                self.svc.send_answer(GUARDED, "# Javob", reply_to=11, key=11)
        self.assertEqual(self.svc.tg.sends(), [])

    def test_raw_latex_in_other_groups_still_goes_with_the_rich_text(self):
        def render(*a, **k):
            self.svc.last_fallbacks = [r"\weird{x}"]
            return self.page(2)

        with mock.patch.object(self.svc, "handwritten_pages", side_effect=render):
            self.svc.send_answer(OTHER, "# Javob", reply_to=11, key=11)
        self.assertEqual(self.svc.tg.sends(), ["send_rich_message"])

    def test_other_groups_still_get_the_rich_answer(self):
        self.answer(OTHER, 2)
        self.assertEqual(self.svc.tg.sends(), ["send_rich_message"])

    def test_someone_elses_new_message_is_not_counted_as_ours(self):
        self.assertNotIn(5, self.answer(GUARDED, 2))


class BannedWordingTest(unittest.TestCase):
    def test_the_caption_the_owner_rejected_is_nowhere_in_the_code(self):
        # the owner's decision of 2026-11-06: never use this wording
        banned = "Yechim daftar " + "ko'rinishida"
        for path in [*(ROOT / "tgsolver").glob("*.py"), *(ROOT / "prompts").glob("*.md")]:
            self.assertNotIn(banned, path.read_text(encoding="utf-8"), path.name)


class RealConfigTest(unittest.TestCase):
    def test_the_two_guarded_groups_are_listed(self):
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        self.assertLessEqual({"matematika_chat5", "icc_kimyo_guruh"}, set(cfg["pages_only"]))


if __name__ == "__main__":
    unittest.main()
