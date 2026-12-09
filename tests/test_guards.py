"""Gates that keep a reply out of the group (decision of 2026-11-04).

Case: a photo showed (x+y)dy+(2x+2y⁻¹)dx=0. The first reply said it has no simple integrating
factor; a follow-up request got a second reply that silently read 2y−1 and solved another
equation, and the checker called it "correct". Now a changed reading, a statement that does
not match the photo, or a contradiction with an answer already posted goes to Saved Messages.
"""

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from rawsql import raw

from tgsolver import service
from tgsolver.service import SOLVE_SCHEMA, TRIAGE_SCHEMA, VERIFY_SCHEMA, Service

ROOT = Path(__file__).resolve().parent.parent
GROUP, ME, HER = "grp", 1808327630, 8615538871
GOOD = "**Shart.** $2+2$ ni hisoblang.\n\n## Javob\n\n$4$"


class FakeTg:
    def __init__(self):
        self.calls = []

    def call(self, tool, args, timeout=120):
        self.calls.append((tool, args))
        return {"sent": True, "message_id": 900 + len(self.calls), "blocks": []}

    def close(self):
        pass

    def chats(self):
        return [a["chat_id"] for t, a in self.calls if t == "send_rich_message"]

    def texts(self):
        return "\n".join(a["text"] for t, a in self.calls if t == "send_rich_message")


def now_iso(offset=0):
    return datetime.fromtimestamp(datetime.now().timestamp() + offset, timezone.utc).isoformat()


class GuardTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        cfg.update(data_dir=tmp.name, chats=[GROUP], live=True, mirror=[])
        self.svc = Service(cfg)
        self.addCleanup(self.svc.store.db.close)
        self.svc.tg = FakeTg()
        self.svc.download = lambda chat, mid: Path(tmp.name) / f"{mid}.jpg"
        self.inputs = {}
        self.solve = {
            "status": "solved",
            "problem_statement": "2+2",
            "final_answer": "4",
            "message": GOOD,
            "confidence": 0.9,
            "figures": [],
            "reading_changed": False,
        }
        self.verify = {
            "verdict": "correct",
            "independent_answer": "4",
            "issues": "",
            "figure_ok": True,
            "bad_figures": [],
            "statement_matches": True,
            "contradicts_earlier": False,
        }

    def fake_run(self, model, system, user, schema, images=(), timeout=0, **kw):
        if schema in (TRIAGE_SCHEMA, service.FIRST_LOOK_SCHEMA):
            return {
                "kind": getattr(self, "kind", "task"),
                "reason": "",
                "reply_to_id": 11,
                "summary": "2+2",
            }
        self.inputs[id(schema)] = user
        return dict(self.solve if schema is SOLVE_SCHEMA else self.verify)

    def run_request(self):
        st = self.svc.store
        st.add(
            GROUP,
            {
                "id": 10,
                "sender": f"G [id={HER}]",
                "date": now_iso(-60),
                "text": "",
                "media": "photo",
            },
            ME,
        )
        st.add(
            GROUP,
            {"id": 11, "sender": f"G [id={HER}]", "date": now_iso(), "text": "8 misolga yordam"},
            ME,
        )
        batch = st.rows(GROUP, [11])
        with mock.patch.object(service.llm, "run", self.fake_run):
            self.svc.process(batch)
        return self.svc.tg.chats()

    def test_a_checked_answer_still_reaches_the_group(self):
        self.assertEqual(self.run_request(), [GROUP])

    def test_a_changed_reading_goes_to_the_group_with_a_warning(self):
        # owner decision of 2026-11-09 (DECISION-004): 5 of 5 decidable drafts of this gate were right
        # DECISION-013: the reader gets the solver's own specific sentence, never the generic "could not read" banner
        self.solve["reading_changed"] = True  # "y⁻¹ looks like a typo, read as y−1"
        self.solve["reading_note"] = "Rasmda y⁻¹ yoki y−1 ko'rinadi: y−1 olindi."
        self.assertEqual(self.run_request(), [GROUP])
        self.assertIn("Rasmda y⁻¹ yoki y−1 ko'rinadi: y−1 olindi.", self.svc.tg.texts())
        self.assertNotIn("Rasmdagi shartni to'liq aniq o'qib bo'lmadi", self.svc.tg.texts())

    def test_a_changed_reading_without_a_specific_note_carries_no_banner(self):
        self.solve["reading_changed"] = True
        self.assertEqual(self.run_request(), [GROUP])
        self.assertNotIn("o'qib bo'lmadi", self.svc.tg.texts())
        self.assertNotIn("⚠️", self.svc.tg.texts())

    def test_a_changed_reading_the_checker_rejects_still_goes_to_saved(self):
        self.solve["reading_changed"] = True
        self.verify["statement_matches"] = False  # the checker sees another task in the photo
        self.assertEqual(self.run_request(), ["me"])
        self.assertNotIn("Rasmdagi shartni", self.svc.tg.texts())

    def test_a_right_answer_carries_no_warning(self):
        self.assertEqual(self.run_request(), [GROUP])
        self.assertNotIn("⚠️", self.svc.tg.texts())

    def test_a_statement_that_does_not_match_the_photo_goes_to_saved(self):
        self.verify["statement_matches"] = False  # even though the checker said "correct"
        self.assertEqual(self.run_request(), ["me"])

    def test_a_reply_contradicting_an_earlier_answer_goes_to_saved(self):
        self.svc.store.record_sent(
            GROUP, [800], "reply", GROUP, 10, [9, 10], "8) μ yo'q, shartni tekshiring"
        )
        self.verify["contradicts_earlier"] = True
        self.assertEqual(self.run_request(), ["me"])
        # the earlier answer was shown to both the solver and the checker
        for schema in (SOLVE_SCHEMA, VERIFY_SCHEMA):
            self.assertIn("<earlier_answer>\n8) μ yo'q", self.inputs[id(schema)])

    def test_the_contradiction_flag_alone_means_nothing_without_an_earlier_answer(self):
        self.verify["contradicts_earlier"] = True
        self.assertEqual(self.run_request(), [GROUP])
        self.assertNotIn("<earlier_answer>", self.inputs[id(SOLVE_SCHEMA)])


class DeletedPhotoTest(GuardTest):
    """Case icc_kimyo_guruh 2026-11-07: one photo of the sender's series was deleted before the
    download, and the whole request failed three times although the asked photos were still there."""

    def gone(self, missing):
        ok = self.svc.download

        def download(chat, mid):
            if mid in missing:
                raise service.NoMediaError(f"download of {chat}/{mid} produced no file")
            return ok(chat, mid)

        self.svc.download = download

    def test_a_deleted_context_photo_does_not_stop_the_request(self):
        self.gone({10})
        self.assertEqual(self.run_request(), [GROUP])

    def test_a_request_whose_own_photos_are_all_gone_closes_as_deleted(self):
        self.gone({20})
        st = self.svc.store
        st.add(
            GROUP,
            {"id": 20, "sender": f"G [id={HER}]", "date": now_iso(), "text": "", "media": "photo"},
            ME,
        )
        with mock.patch.object(service.llm, "run", self.fake_run):
            self.svc.process(st.rows(GROUP, [20]))
        self.assertEqual(self.svc.tg.chats(), [])
        self.assertEqual(raw(st, "select outcome from jobs").fetchone()[0], "deleted")

    def test_text_with_a_deleted_photo_is_still_solved(self):
        self.gone({10, 11})
        self.svc.store.add(
            GROUP,
            {
                "id": 10,
                "sender": f"G [id={HER}]",
                "date": now_iso(-60),
                "text": "",
                "media": "photo",
            },
            ME,
        )
        self.svc.store.add(
            GROUP,
            {
                "id": 11,
                "sender": f"G [id={HER}]",
                "date": now_iso(),
                "text": "8 misolga yordam",
                "media": "photo",
            },
            ME,
        )
        with mock.patch.object(service.llm, "run", self.fake_run):
            self.svc.process(self.svc.store.rows(GROUP, [11]))
        self.assertEqual(self.svc.tg.chats(), [GROUP])


class ReplyTargetPhotoTest(GuardTest):
    """Case Kimyo_masala_yech1m 2026-11-06: a member answered another member's task photo with a
    worked solution; the photo was never shown to the model, so it could only guess the task."""

    OTHER = 7116736121

    def request(self, reply_to):
        st, got = self.svc.store, []
        ok = self.svc.download
        self.svc.download = lambda chat, mid: got.append(mid) or ok(chat, mid)
        st.add(
            GROUP,
            {
                "id": 5,
                "sender": f"O [id={self.OTHER}]",
                "date": now_iso(-3 * 86400),
                "text": "26 ni korib beringlar",
                "media": "photo",
            },
            ME,
        )
        for i in range(30, 40):  # the replier's own recent photos fill max_images
            st.add(
                GROUP,
                {
                    "id": i,
                    "sender": f"G [id={HER}]",
                    "date": now_iso(-30),
                    "text": "",
                    "media": "photo",
                },
                ME,
            )
        st.add(
            GROUP,
            {
                "id": 41,
                "sender": f"G [id={HER}]",
                "date": now_iso(),
                "text": "26. n = 3, javob C3H6",
                "reply_to": reply_to,
            },
            ME,
        )
        with mock.patch.object(service.llm, "run", self.fake_run):
            self.svc.process(st.rows(GROUP, [41]))
        return got

    def test_the_replied_photo_is_shown_even_when_old_and_from_another_member(self):
        got = self.request(reply_to=5)
        self.assertEqual(got[0], 5)
        self.assertLessEqual(len(got), self.svc.cfg["max_images"])

    def test_another_members_photo_stays_out_without_a_reply(self):
        self.assertNotIn(5, self.request(reply_to=None))

    def test_a_reply_to_our_answer_shows_the_photo_that_answer_solved(self):
        # oliy_matematika_tv 2746044: "Xato bu" under our answer to another member's photo
        self.svc.store.record_sent(GROUP, [800, 801], "reply", GROUP, 5, [5], "javob")
        self.assertEqual(self.request(reply_to=801)[0], 5)

    def test_a_reply_to_a_message_we_did_not_post_adds_nothing(self):
        self.assertNotIn(5, self.request(reply_to=801))


class ImageDocumentTest(GuardTest):
    """Case oliy_matematika_tv 2746126: a picture sent as a file ("document: ...jpg") was never shown
    to the model, which answered that it could not see the image."""

    def test_a_picture_sent_as_a_file_is_shown(self):
        st, got = self.svc.store, []
        ok = self.svc.download
        self.svc.download = lambda chat, mid: got.append(mid) or ok(chat, mid)
        st.add(
            GROUP,
            {
                "id": 50,
                "sender": f"G [id={HER}]",
                "date": now_iso(),
                "text": "Shunga yordam berviringlar",
                "media": "document: -2147483648_-210279.jpg",
            },
            ME,
        )
        with mock.patch.object(service.llm, "run", self.fake_run):
            self.svc.process(st.rows(GROUP, [50]))
        self.assertEqual(got, [50])

    def test_which_media_count_as_pictures(self):
        for media in ("photo", "document: IMG_4268.JPG", "document: 01.png", "document: a.webp"):
            self.assertTrue(service.is_image(media), media)
        for media in (
            None,
            "",
            "video",
            "document: Lection 1.pdf",
            "document: x.zip",
            "document: plan.dxf",
            "document: notes.md",
        ):
            self.assertFalse(service.is_image(media), media)

    def test_a_png_saved_under_a_jpg_name_is_sent_as_png(self):
        self.assertEqual(service.llm.media_type(b"\x89PNG\r\n\x1a\n...", ".jpg"), "image/png")
        self.assertEqual(service.llm.media_type(b"\xff\xd8\xff\xe0", ".png"), "image/jpeg")
        self.assertEqual(
            service.llm.media_type(b"RIFF\x00\x00\x00\x00WEBPVP8 ", ".jpg"), "image/webp"
        )
        self.assertEqual(service.llm.media_type(b"????", ".png"), "image/png")


class ChemistryGateTest(GuardTest):
    UNBALANCED = "**Shart.** H2 yonadi.\n\n$$\\mathrm{H_2}+\\mathrm{O_2}\\rightarrow\\mathrm{H_2O}$$\n\n## Javob\n\n$1$"

    def test_an_unbalanced_reaction_goes_out_with_a_warning_if_the_checker_passed_it(self):
        # owner decision of 2026-11-09 (DECISION-004): 4 of 4 chemistry stops were right answers
        self.solve["message"] = self.UNBALANCED
        self.assertEqual(self.run_request(), [GROUP])
        self.assertIn("Avtomatik kimyo tekshiruvi", self.svc.tg.texts())

    def test_an_unbalanced_reaction_the_checker_rejects_goes_to_saved_with_both_reasons(self):
        self.solve["message"] = self.UNBALANCED
        self.verify.update(verdict="incorrect", issue_kind="answer", issues="wrong product")
        self.assertEqual(self.run_request(), ["me"])
        detail = raw(self.svc.store, "select detail from jobs").fetchone()[0]
        self.assertIn("tekshiruv: incorrect", detail)
        self.assertIn("ham: chem", detail)

    def test_a_balanced_reaction_is_posted(self):
        self.solve["message"] = (
            "**Shart.** H2 yonadi.\n\n$$2\\mathrm{H_2}+\\mathrm{O_2}\\rightarrow2\\mathrm{H_2O}$$\n\n## Javob\n\n$1$"
        )
        self.assertEqual(self.run_request(), [GROUP])


class ConfirmTest(GuardTest):
    test_a_changed_reading_without_a_specific_note_carries_no_banner = (
        None  # a bare confirmation still goes to Saved
    )
    """Decision of 2026-11-08: a person who asks "to'g'rimi?" about a right solution gets a short
    confirmation, but only when the checker agrees; unasked, a right solution still gets nothing."""
    OK = "To'g'ri ✅ Javob: 4."

    def setUp(self):
        super().setUp()
        self.kind = "check"
        self.solve.update(status="solution_is_correct", message=self.OK)

    def test_an_asked_confirmation_reaches_the_group(self):
        self.assertEqual(self.run_request(), [GROUP])
        self.assertIn("Mode: confirm", self.inputs[id(VERIFY_SCHEMA)])

    def test_a_confirmation_the_checker_rejects_goes_to_saved(self):
        self.verify.update(verdict="incorrect", issues="the posted answer is 5, not 4")
        self.assertEqual(self.run_request(), ["me"])

    def test_nothing_is_posted_when_nobody_asked(self):
        self.solve["message"] = ""
        self.assertEqual(self.run_request(), [])
        self.assertNotIn(id(VERIFY_SCHEMA), self.inputs)

    def test_a_changed_reading_goes_to_the_group_with_a_warning(self):
        # DECISION-004 covers solved answers: a bare "To'g'ri ✅" has no **Shart.** that would show the
        # reading the warning points to, so a confirmation on a changed reading still goes to Saved
        self.solve["reading_changed"] = True
        self.assertEqual(self.run_request(), ["me"])

    def test_a_task_never_turns_into_a_bare_confirmation(self):
        self.kind = "task"
        self.assertEqual(self.run_request(), [])


class DisputeTest(GuardTest):
    """Decision of 2026-11-08 (kimyodan_masalalar_guruh 2642593, "2ci savolni xato yechdi"): when the
    person says our answer is wrong, a checked correction goes out; without a dispute it stays a draft."""

    def dispute(self, disputed, verdict="correct"):
        self.svc.store.record_sent(GROUP, [800], "reply", GROUP, 10, [9, 10], "2) javob 2,8")
        self.verify.update(contradicts_earlier=True, verdict=verdict)
        self.solve["disputed"] = disputed
        return self.run_request()

    def test_a_checked_correction_of_a_disputed_answer_reaches_the_group(self):
        self.assertEqual(self.dispute(True), [GROUP])

    def test_a_disputed_correction_the_checker_rejects_goes_to_saved(self):
        self.assertEqual(self.dispute(True, verdict="incorrect"), ["me"])

    def test_without_a_dispute_a_contradiction_still_goes_to_saved(self):
        self.assertEqual(self.dispute(False), ["me"])


class ManyPhotosTest(GuardTest):
    """Milliy_Sertifikat_BMBA 1014700: seven photos in one request reached the model as one (the start
    of the slice went negative), and that one had been deleted, so the model saw nothing."""

    def request(self, n):
        st, got = self.svc.store, []
        ok = self.svc.download
        self.svc.download = lambda chat, mid: got.append(mid) or ok(chat, mid)
        for i in range(n):
            st.add(
                GROUP,
                {
                    "id": 60 + i,
                    "sender": f"G [id={HER}]",
                    "date": now_iso(),
                    "text": "",
                    "media": "photo",
                },
                ME,
            )
        with mock.patch.object(service.llm, "run", self.fake_run):
            self.svc.process(st.rows(GROUP, [60 + i for i in range(n)]))
        return got

    def test_every_photo_up_to_the_limit_is_shown(self):
        for n in (1, 3, 5, 7, 8):
            with self.subTest(photos=n):
                self.assertEqual(self.request(n)[-n:], [60 + i for i in range(n)])

    def test_more_than_the_limit_keeps_the_newest(self):
        got = self.request(11)
        self.assertEqual(got, [60 + i for i in range(3, 11)])  # 8 newest of 11


class RecheckLimitTest(GuardTest):
    """Owner decision of 2026-11-09: one answer is re-checked at most three times; a fourth dispute of
    the same chain goes to Saved Messages (Milliy_Sertifikat_BMBA 1014620 -> 1014638)."""

    def chain(self, corrections):
        st, got = self.svc.store, []
        ok = self.svc.download
        self.svc.download = lambda chat, mid: got.append(mid) or ok(chat, mid)
        st.add(
            GROUP,
            {
                "id": 9,
                "sender": f"X [id={HER}]",
                "date": now_iso(-600),
                "text": "",
                "media": "photo",
            },
            ME,
        )
        st.add(
            GROUP,
            {
                "id": 10,
                "sender": f"X [id={HER}]",
                "date": now_iso(-590),
                "text": "shu misolni ko'rib bering",
            },
            ME,
        )
        st.record_sent(GROUP, [800], "reply", GROUP, 10, [10], "javob -10")
        answer = 800
        for k in range(corrections):
            st.add(
                GROUP,
                {
                    "id": 20 + k,
                    "sender": f"B [id=77]",
                    "date": now_iso(-500 + k),
                    "text": "xato",
                    "reply_to": answer,
                },
                ME,
            )
            st.finish(GROUP, 77, [20 + k], "replied")
            answer = 810 + k
            st.record_sent(
                GROUP, [answer], "reply", GROUP, 20 + k, [20 + k], "Oldingi javob to'g'ri"
            )
        st.add(
            GROUP,
            {
                "id": 40,
                "sender": f"B [id=77]",
                "date": now_iso(),
                "text": "Endi 3-qatorda xato",
                "reply_to": answer,
            },
            ME,
        )
        self.solve["disputed"] = True
        with mock.patch.object(service.llm, "run", self.fake_run):
            self.svc.process(st.rows(GROUP, [40]))
        return self.svc.tg.chats(), got

    def test_the_third_recheck_is_still_posted(self):
        self.assertEqual(self.chain(2)[0], [GROUP])

    def test_the_fourth_dispute_goes_to_saved(self):
        self.assertEqual(self.chain(3)[0], ["me"])

    def test_the_task_photo_is_found_through_every_correction(self):
        self.assertIn(9, self.chain(2)[1])


class DrawingRequestTest(GuardTest):
    """Owner decision of 2026-11-09 (Milliy_Sertifikat_BMBA 1014645): a request to see an answered task
    as a drawing is answered with the drawing; with no drawing at all it goes to Saved Messages. A drawing the checker
    rejects twice is sent anyway (DECISION-021)."""

    def test_a_drawing_request_without_a_drawing_goes_to_saved(self):
        self.solve["drawing_only"] = True  # figures == []: nothing was drawn
        self.assertEqual(self.run_request(), ["me"])

    def test_a_rejected_drawing_is_sent_anyway(self):
        self.solve.update(drawing_only=True, figures=[{"needed": True}])
        self.svc.draw = lambda *a, **k: {1: (Path("f1.png"), "chizma")}
        self.verify.update(figure_ok=False, bad_figures=[1])
        self.assertEqual(self.run_request(), [GROUP])

    def test_an_ordinary_answer_still_goes_out_without_a_drawing(self):
        self.solve["drawing_only"] = False
        self.assertEqual(self.run_request(), [GROUP])


class OwnerRemarkTest(GuardTest):
    """oliy_matematika_tv 2745643: the owner's second account wrote "the model misread problems 3 and 4";
    with the dispute rule that remark must not read as a member disputing the answer."""

    def test_the_owners_second_account_is_named_as_the_owner(self):
        st, other = self.svc.store, sorted(self.svc.owners - {ME})[0]
        st.add(
            GROUP,
            {
                "id": 11,
                "sender": f"narzullayev.me [id={other}]",
                "date": now_iso(),
                "text": "model xato o'qigan",
            },
            ME,
        )
        st.add(GROUP, {"id": 12, "sender": f"G [id={HER}]", "date": now_iso(), "text": "xato"}, ME)
        text = self.svc.chat_text([], st.rows(GROUP, [11, 12]), [])
        self.assertIn("GROUP OWNER (second account): model xato", text)
        self.assertNotIn("GROUP OWNER (second account): xato", text)

    def test_the_triage_prompt_keeps_owner_remarks_out_of_disputes(self):
        self.assertIn(
            "A remark of the GROUP OWNER (either account) is\nnever such a dispute",
            service.prompt("triage"),
        )


class DecorativeTextTest(GuardTest):
    """Case Kimyo_masala_yech1m 283380: a task typed in a decorative font was taken for an ad."""

    FANCY = "150 𝗀 40 % ᥣꪱᜒ ოꪱᜒડ ડυᥣ𝖿ɑ𝗍 ౿𝗋ꪱᜒ𝗍ოɑડꪱᜒ 𝗍𝗈'ɣꪱᜒ𐓣𝗀ɑ𐓣ᑯꪱᜒ𝗋"

    def test_the_model_sees_plain_letters(self):
        st = self.svc.store
        st.add(
            GROUP, {"id": 11, "sender": f"G [id={HER}]", "date": now_iso(), "text": self.FANCY}, ME
        )
        text = self.svc.chat_text([], st.rows(GROUP, [11]), [])
        self.assertIn("150 g 40 % li mis sulfat eritmasi to'yingandir", text)

    def test_real_symbols_and_cyrillic_stay_as_they_are(self):
        for t in (
            "ρ = 1000 kg/m³, υ = 5 m/s, ɣ-nurlanish",
            "Ҳа, шунақа экан. Раҳмат.",
            "x ∈ (−∞; 1)",
        ):
            self.assertEqual(service.plain(t), t)


class RepliesAboutTest(unittest.TestCase):
    def test_only_live_answers_about_these_messages(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)  # runs after the database is closed
        st = service.Store(Path(tmp.name) / "t.db")
        self.addCleanup(st.db.close)
        if True:
            st.record_sent("g", [1, 2], "reply", "g", 10, [9, 10], "two-part answer")
            st.record_sent("g", [3], "reply", "g", 20, [20], "other task")
            st.record_sent("g", [4], "reply", "g", 30, [10], "deleted answer")
            st.record_sent("me", [5], "draft", "g", 10, [10], "a draft is not posted")
            st.record_sent("h", [6], "reply", "h", 10, [10], "another chat")
            st.mark_deleted("g", 4)
            self.assertEqual(st.replies_about("g", [10]), ["two-part answer"])  # once, not per part
            self.assertEqual(
                st.replies_about("g", [9]), ["two-part answer"]
            )  # any id of the request
            self.assertEqual(st.replies_about("g", [99]), [])


if __name__ == "__main__":
    unittest.main()


class CheckerIssueKindTest(GuardTest):
    """Owner decision of 2026-11-09 (DECISION-004): two checker stops were only about an incomplete
    **Shart.** while every answer was right; such a reply is reformatted and posted."""

    def fake_run(self, model, system, user, schema, images=(), timeout=0, **kw):
        if schema is service.REPAIR_SCHEMA:
            self.repaired = user
            return {"message": "**Shart.** $2+2$ ni hisoblang. A) 3 B) 4\n\n## Javob\n\n$4$"}
        return super().fake_run(model, system, user, schema, images, timeout)

    def test_a_format_only_complaint_is_repaired_and_posted(self):
        self.verify.update(
            verdict="incorrect", issue_kind="format", issues="Shart omits the options A) 3 B) 4"
        )
        self.assertEqual(self.run_request(), [GROUP])
        self.assertIn("Shart omits the options", self.repaired)
        self.assertIn("A) 3 B) 4", self.svc.tg.texts())

    def test_a_wrong_answer_still_goes_to_saved(self):
        self.verify.update(verdict="incorrect", issue_kind="answer", issues="the answer is 5")
        self.assertEqual(self.run_request(), ["me"])
        self.assertFalse(hasattr(self, "repaired"))

    def test_format_with_a_mismatched_statement_is_not_repaired(self):
        self.verify.update(verdict="incorrect", issue_kind="format", statement_matches=False)
        self.assertEqual(self.run_request(), ["me"])
        self.assertFalse(hasattr(self, "repaired"))

    def test_unsure_is_never_treated_as_format(self):
        self.verify.update(verdict="unsure", issue_kind="format")
        self.assertEqual(self.run_request(), ["me"])

    def test_the_schema_asks_the_checker_for_the_kind(self):
        self.assertIn("issue_kind", VERIFY_SCHEMA["required"])


class RemovedPhotoQuestionTest(unittest.TestCase):
    """Owner decision of 2026-11-09: when a guard bot removed the photo and the task cannot be read
    without it, the request is closed silently: no "rasm ochilmadi, qayta yuboring" question, no draft."""

    def setUp(self):
        self.g = GuardTest("run_request")
        self.g.setUp()
        self.addCleanup(self.g.doCleanups)
        ok = self.g.svc.download

        def download(chat, mid):
            if mid == 10:
                raise service.NoMediaError(f"download of {chat}/{mid} produced no file")
            return ok(chat, mid)

        self.g.svc.download = download
        self.g.solve.update(
            status="need_clarification",
            message="Rasm ochilmadi.",
            question="Rasm ochilmadi, iltimos qayta yuboring.",
        )

    def outcome(self):
        return raw(self.g.svc.store, "select outcome from jobs").fetchone()[0]

    def test_no_question_and_no_draft_when_the_photo_was_removed(self):
        self.assertEqual(self.g.run_request(), [])
        self.assertEqual([t for t, _ in self.g.svc.tg.calls if t == "reply_to_message"], [])
        self.assertEqual(self.outcome(), "deleted")

    def test_cannot_solve_without_the_photo_is_also_silent(self):
        self.g.solve["status"] = "cannot_solve"
        self.assertEqual(self.g.run_request(), [])
        self.assertEqual(self.outcome(), "deleted")

    def test_the_text_is_still_solved_when_it_holds_the_task(self):
        self.g.solve.update(status="solved", message=GOOD)
        self.assertEqual(self.g.run_request(), [GROUP])

    def test_with_the_photo_in_place_the_question_is_still_asked(self):
        self.g.svc.download = lambda chat, mid: Path("x.jpg")
        self.g.svc.cfg["ask_questions"] = True  # DECISION-012: off by default, the mechanism stays
        self.g.run_request()
        self.assertNotEqual(self.outcome(), "deleted")
        self.assertEqual(
            [t for t, _ in self.g.svc.tg.calls if t == "reply_to_message"], ["reply_to_message"]
        )


class CalcGateTest(GuardTest):
    """2026-11-10: a reply whose number equalities do not hold goes out with the calculation warning."""

    WRONG = "**Shart.** 2+2.\n\n$$2+2=5$$\n\n## Javob\n\n$5$"

    def test_a_wrong_equality_goes_out_with_a_warning(self):
        self.solve["message"] = self.WRONG
        self.assertEqual(self.run_request(), [GROUP])
        self.assertIn("Avtomatik hisob tekshiruvi", self.svc.tg.texts())

    def test_right_equalities_carry_no_warning(self):
        self.solve["message"] = "**Shart.** 2+2.\n\n$$2+2=4$$\n\n## Javob\n\n$4$"
        self.assertEqual(self.run_request(), [GROUP])
        self.assertNotIn("Avtomatik hisob tekshiruvi", self.svc.tg.texts())

    def test_a_wrong_equality_the_checker_rejects_still_drafts(self):
        self.solve["message"] = self.WRONG
        self.verify.update(verdict="incorrect", issue_kind="answer", issues="2+2 is 4")
        self.assertEqual(self.run_request(), ["me"])


class StepRepairTest(GuardTest):
    """DECISION-011 (owner, 2026-11-20): the final answer is right and one step is wrong: the step is corrected and the
    reply is checked again; only a reply the second check confirms is posted."""

    FIXED = "**Shart.** $2+2$ ni hisoblang.\n\nQadam tuzatildi: jadval qatori to'g'ri.\n\n## Javob\n\n$4$"

    def setUp(self):
        super().setUp()
        self.verdicts = []  # one verdict per verify call, in order; then self.verify
        self.verify_calls = 0
        self.repairs = []

    def fake_run(self, model, system, user, schema, images=(), timeout=0, **kw):
        if schema is service.REPAIR_SCHEMA:
            self.repairs.append((system, user))
            return {"message": self.FIXED}
        if schema is VERIFY_SCHEMA:
            self.verify_calls += 1
            if self.verdicts:
                return dict(self.verdicts.pop(0))
        return super().fake_run(model, system, user, schema, images, timeout)

    def step(self, **kw):
        return dict(
            self.verify,
            verdict="incorrect",
            issue_kind="step",
            issues="row A2B5 of the table is wrong",
            **kw,
        )

    def test_a_confirmed_correction_is_posted(self):
        self.verdicts = [self.step(), dict(self.verify, issue_kind="none")]
        self.assertEqual(self.run_request(), [GROUP])
        self.assertIn("Qadam tuzatildi", self.svc.tg.texts())
        self.assertEqual(self.verify_calls, 2)
        self.assertIn(
            "row A2B5 of the table is wrong", self.repairs[0][1]
        )  # the repairer is told what is wrong
        self.assertIn("ONE mistake", self.repairs[0][0])

    def test_a_correction_the_second_check_rejects_goes_to_saved(self):
        self.verdicts = [self.step(), dict(self.verify, verdict="incorrect", issue_kind="answer")]
        self.assertEqual(self.run_request(), ["me"])
        self.assertNotIn("Qadam tuzatildi", self.svc.tg.texts())

    def test_the_second_check_must_be_fully_correct(self):
        self.verdicts = [self.step(), dict(self.verify, verdict="unsure", issue_kind="none")]
        self.assertEqual(self.run_request(), ["me"])

    def test_a_wrong_answer_is_never_repaired_as_a_step(self):
        self.verdicts = [dict(self.verify, verdict="incorrect", issue_kind="answer")]
        self.assertEqual(self.run_request(), ["me"])
        self.assertEqual(self.repairs, [])
        self.assertEqual(self.verify_calls, 1)

    def test_a_mismatched_statement_is_not_repaired_as_a_step(self):
        self.verdicts = [self.step(statement_matches=False)]
        self.assertEqual(self.run_request(), ["me"])
        self.assertEqual(self.repairs, [])

    def test_the_repair_can_be_switched_off(self):
        self.svc.cfg["step_repair"] = False
        self.verdicts = [self.step()]
        self.assertEqual(self.run_request(), ["me"])
        self.assertEqual(self.repairs, [])

    def test_a_correct_reply_costs_no_second_check(self):
        self.assertEqual(self.run_request(), [GROUP])
        self.assertEqual(self.verify_calls, 1)
        self.assertEqual(self.repairs, [])

    def test_the_schema_knows_the_step_kind(self):
        self.assertIn("step", VERIFY_SCHEMA["properties"]["issue_kind"]["enum"])
        self.assertIn("statement_difference_matters", VERIFY_SCHEMA["required"])


class CosmeticStatementTest(GuardTest):
    """DECISION-011: a statement that differs from the photo in a way that changes no result goes out with the reading
    warning; a difference that matters still drafts."""

    def mismatch(self, matters):
        self.verify.update(
            statement_matches=False,
            statement_difference_matters=matters,
            issues="Shart writes 4Fe(OH)3 where the book prints Fe(OH)3",
        )

    def test_a_cosmetic_difference_is_posted_without_a_generic_banner(self):
        self.mismatch(False)
        self.assertEqual(self.run_request(), [GROUP])
        self.assertNotIn(
            "Rasmdagi shartni to'liq aniq o'qib bo'lmadi", self.svc.tg.texts()
        )  # DECISION-013: no generic banner

    def test_a_difference_that_matters_goes_to_saved(self):
        self.mismatch(True)
        self.assertEqual(self.run_request(), ["me"])

    def test_a_missing_flag_is_treated_as_mattering(self):
        self.verify.update(statement_matches=False)
        self.assertEqual(self.run_request(), ["me"])

    def test_a_cosmetic_difference_with_a_wrong_verdict_still_drafts(self):
        self.mismatch(False)
        self.verify.update(verdict="incorrect", issue_kind="answer")
        self.assertEqual(self.run_request(), ["me"])

    def test_it_can_be_switched_off(self):
        self.svc.cfg["cosmetic_statement_ok"] = False
        self.mismatch(False)
        self.assertEqual(self.run_request(), ["me"])

    def test_the_helper(self):
        v = {
            "verdict": "correct",
            "statement_matches": False,
            "statement_difference_matters": False,
        }
        self.assertTrue(service.cosmetic_difference(v, {}))
        self.assertFalse(service.cosmetic_difference(dict(v, statement_matches=True), {}))
        self.assertFalse(
            service.cosmetic_difference(dict(v, statement_difference_matters=True), {})
        )
        self.assertFalse(service.cosmetic_difference(dict(v, verdict="unsure"), {}))


class RedrawTest(GuardTest):
    """2026-11-23, TVfizika_group 214636: a drawing the checker rejected was dropped and the reply went out with one
    picture less. Now the rejected drawing is redrawn once with the checker's remarks and sent without a second
    check (DECISION-024: the check cost a full Opus verify and DECISION-021 sends the drawing anyway)."""

    def setUp(self):
        super().setUp()
        self.mode = False  # the inherited GuardTest cases run with the plain fakes
        self.draws, self.verifies, self.redraws = [], 0, 0
        self.svc.draw = lambda specs, chat, target, paths, first=1: (
            self.draws.append((first, specs)) or {first: (Path(f"f{first}.png"), "chizma")}
        )

    def fake_run(self, model, system, user, schema, images=(), timeout=0, **kw):
        if not self.mode:
            return super().fake_run(model, system, user, schema, images, timeout, **kw)
        if schema not in (
            TRIAGE_SCHEMA,
            service.FIRST_LOOK_SCHEMA,
            SOLVE_SCHEMA,
            VERIFY_SCHEMA,
        ) and "figures" in schema.get("properties", {}):
            self.redraws += 1
            self.redraw_user = user
            return {"figures": [{"needed": True, "title": "better"}]}
        if schema is VERIFY_SCHEMA:
            self.verifies += 1
            ok = self.verifies > 1 and self.second_ok
            return dict(
                self.verify, figure_ok=ok, bad_figures=[] if ok else [1], issues="vectors missing"
            )
        return super().fake_run(model, system, user, schema, images, timeout, **kw)

    def test_a_rejected_drawing_is_redrawn_with_the_remarks(self):
        self.mode, self.second_ok = True, True
        self.solve.update(figures=[{"needed": True, "title": "t"}])
        self.assertEqual(self.run_request(), [GROUP])
        self.assertEqual(self.redraws, 1)
        self.assertIn("vectors missing", self.redraw_user)
        self.assertEqual([f for f, _ in self.draws], [1, 1])  # the redraw keeps the number
        self.assertEqual(self.draws[-1][1][0]["title"], "better")

    def test_the_redrawn_drawing_goes_out_without_a_second_check(self):
        self.mode, self.second_ok = True, False
        self.solve.update(figures=[{"needed": True, "title": "t"}])
        self.assertEqual(self.run_request(), [GROUP])
        self.assertEqual(self.redraws, 1)  # one redraw, never a loop
        self.assertEqual(self.verifies, 1)  # DECISION-024: no second verify
        self.assertEqual(self.svc.counters.get("redrawn"), 1)
        photos = [
            p for tool, a in self.svc.tg.calls if tool == "send_rich_message" for p in a["photos"]
        ]
        self.assertIn("f1.png", photos)


CHAIN_SPEC = {"needed": True, "title": "zanjir", "scheme": {"kind": "chain"}}
VESSELS_SPEC = {"needed": True, "title": "kolbalar", "scheme": {"kind": "vessels"}}


class SituationTest(GuardTest):
    """DECISION-025 (owner, 2026-12-08): every drawing a chain of computing steps (both answers of that morning) ->
    one call adds the drawing of the situation in front of the chains, marks renumbered."""

    def setUp(self):
        super().setUp()
        self.draws, self.asked, self.reply = [], 0, None
        self.svc.draw = lambda specs, chat, target, paths, first=1: (
            self.draws.append(specs)
            or {n: (Path(f"f{n}.png"), s.get("title", "")) for n, s in enumerate(specs, first)}
        )

    def fake_run(self, model, system, user, schema, images=(), timeout=0, **kw):
        if schema is service.SITUATION_SCHEMA:
            self.asked += 1
            self.situation_system = system
            return self.reply
        return super().fake_run(model, system, user, schema, images, timeout, **kw)

    def test_a_situation_drawing_goes_before_the_chain(self):
        self.solve.update(
            figures=[CHAIN_SPEC],
            message=GOOD.replace("\n\n## Javob", "\n\n{{figure 1}}\n\n## Javob"),
        )
        self.reply = {"figures": [{"before": 1, "figure": VESSELS_SPEC}]}
        self.assertEqual(self.run_request(), [GROUP])
        self.assertEqual(self.asked, 1)
        self.assertIn('"vessels"', self.situation_system)
        self.assertEqual([s["title"] for s in self.draws[0]], ["kolbalar", "zanjir"])
        self.assertEqual(self.svc.counters.get("situation_added"), 1)
        photos = [
            p for tool, a in self.svc.tg.calls if tool == "send_rich_message" for p in a["photos"]
        ]
        self.assertEqual(
            [p for p in photos if p.startswith("f")], ["f1.png", "f2.png"]
        )  # after the notebook page

    def test_a_chain_back_is_no_situation_and_the_chain_still_goes_out(self):
        self.solve.update(figures=[CHAIN_SPEC])
        self.reply = {"figures": [{"before": 1, "figure": CHAIN_SPEC}]}
        self.assertEqual(self.run_request(), [GROUP])
        self.assertEqual(self.svc.counters.get("situation_failed"), 1)
        self.assertEqual([s["title"] for s in self.draws[0]], ["zanjir"])

    def test_drawings_that_show_the_situation_ask_nothing(self):
        self.solve.update(figures=[VESSELS_SPEC, CHAIN_SPEC])
        self.assertEqual(self.run_request(), [GROUP])
        self.assertEqual(self.asked, 0)
        self.assertIsNone(self.svc.counters.get("figures_chain_only"))


class WithSituationTest(unittest.TestCase):
    def test_marks_are_renumbered_and_the_new_marks_come_first(self):
        specs, text = service.with_situation(
            ["a", "b"], {2: ["S", "T"]}, "x\n\n{{figure}}\n\ny\n\n{{figure 2}}"
        )
        self.assertEqual(specs, ["a", "S", "T", "b"])
        self.assertEqual(
            text, "x\n\n{{figure 1}}\n\ny\n\n{{figure 2}}\n\n{{figure 3}}\n\n{{figure 4}}"
        )

    def test_a_mark_of_a_missing_drawing_is_left_alone(self):
        self.assertEqual(
            service.with_situation(["a"], {1: ["S"]}, "{{figure 5}}")[1], "{{figure 5}}"
        )
