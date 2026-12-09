"""Owner decision of 2026-11-08: every posted answer ends with the same note saying it was prepared
with AI and checked, in the reply's own language, in groups and private chats alike."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tgsolver.modules.telegram.domain import disclosure
from tgsolver import service

from tgsolver.modules.drawing.infrastructure import handwrite as hw
from tgsolver.modules.telegram.domain.disclosure import (
    FOOTER_NOTES,
    NOTES,
    REACTION_ASK,
    language_of,
    with_note,
)
from tests.test_guards import GROUP, GuardTest

UZ = "# Misol\n\n**Shart.** $2+2$ ni toping.\n\n## Javob\n\n$4$"
UZ_CYR = "# Мисол\n\n**Шарт.** $2+2$ ни топинг. Ҳа.\n\n## Жавоб\n\n$4$"
RU = "# Задача\n\n**Условие.** Найдите $2+2$.\n\n## Ответ\n\n$4$"


class NoteTest(unittest.TestCase):
    def test_the_note_follows_the_language_of_the_reply(self):
        self.assertEqual(language_of(UZ), "uz")
        self.assertEqual(language_of(UZ_CYR), "uz_cyr")
        self.assertEqual(language_of(RU), "ru")
        self.assertEqual(language_of("To'g'ri ✅ Javob: 54 mg."), "uz")
        self.assertEqual(language_of("Верно ✅ Ответ: 54 мг."), "ru")

    def test_the_note_closes_the_reply_as_a_quote_once(self):
        out = with_note(UZ)
        self.assertTrue(out.endswith("\n\n> " + NOTES["uz"]))
        self.assertEqual(with_note(out), out)

    def test_the_owners_wording(self):
        # DECISION-014: one short line, no "mustaqil tekshiruv" claim
        self.assertIn("AI (Claude) yordamida tayyorlandi", NOTES["uz"])
        self.assertIn("xato topsangiz, javob ostida yozing", NOTES["uz"])
        self.assertNotIn("mustaqil", NOTES["uz"])
        self.assertEqual(NOTES, FOOTER_NOTES)

    def test_a_page_draws_the_note_as_a_quote_not_as_text_with_a_bracket(self):
        kinds = [k for k, _ in hw.blocks(with_note(UZ))]
        self.assertEqual(kinds[-1], "quote")
        self.assertNotIn(">", "".join(p for k, p in hw.blocks(with_note(UZ)) if k == "para"))
        with tempfile.TemporaryDirectory() as d:
            before = len(hw.FALLBACKS)
            self.assertTrue(hw.render(with_note(UZ_CYR), Path(d) / "q"))
            self.assertEqual(hw.FALLBACKS[before:], [])


class PostedAnswerTest(GuardTest):
    def posted(self):
        return [a["text"] for t, a in self.svc.tg.calls if t == "send_rich_message"]

    def test_the_reaction_ask_still_works_when_switched_on(self):
        self.svc.cfg["reaction_ask"] = True
        self.assertEqual(self.run_request(), [GROUP])
        self.assertTrue(
            self.posted()[-1].rstrip().endswith(NOTES["uz"] + "\n\n" + REACTION_ASK["uz"])
        )

    def test_a_posted_answer_ends_with_the_note(self):
        self.assertEqual(self.run_request(), [GROUP])
        # DECISION-014: no invitation to react by default; the answer ends with the note
        self.assertTrue(self.posted()[-1].rstrip().endswith(NOTES["uz"]))
        self.assertNotIn(REACTION_ASK["uz"], self.posted()[-1])
        self.assertIn(NOTES["uz"], self.posted()[-1])

    def test_the_note_can_be_switched_off(self):
        self.svc.cfg["ai_note"] = False
        self.run_request()
        self.assertNotIn(NOTES["uz"], self.posted()[-1])

    def test_an_asked_confirmation_carries_it_too(self):
        self.kind = "check"
        self.solve.update(status="solution_is_correct", message="To'g'ri ✅ Javob: 4.")
        self.run_request()
        self.assertTrue(self.posted()[-1].rstrip().endswith(NOTES["uz"]))


if __name__ == "__main__":
    unittest.main()


class WarningTest(unittest.TestCase):
    """DECISION-004: an answer let through by the reading or chemistry gate carries a warning,
    in the reply's own language, before the AI note."""

    def test_the_warning_comes_before_the_note(self):
        from tgsolver.modules.telegram.domain.disclosure import WARNINGS, with_note, with_warnings

        # the reading warning is the solver's own specific sentence (DECISION-013); chem/calc keep their fixed texts
        note = "Rasmda 7 yoki 1 ko'rinadi: 7 olindi."
        text = with_note(
            with_warnings("**Shart.** 2+2.\n\n## Javob\n\n4", ["reading"], {"reading_note": note})
        )
        self.assertLess(text.index(note), text.index(NOTES["uz"]))
        self.assertTrue(text.rstrip().endswith(NOTES["uz"]))
        self.assertNotIn(WARNINGS["reading"]["uz"], text)

    def test_a_reading_warning_without_a_note_adds_nothing(self):
        from tgsolver.modules.telegram.domain.disclosure import with_warnings

        self.assertEqual(with_warnings("**Shart.** 2+2.", ["reading"]), "**Shart.** 2+2.")
        self.assertEqual(
            with_warnings("**Shart.** 2+2.", ["reading"], {"reading_note": "  "}), "**Shart.** 2+2."
        )

    def test_each_language_gets_its_own_warning_once(self):
        from tgsolver.modules.telegram.domain.disclosure import WARNINGS, with_warnings

        for lang, reply in (
            ("uz_cyr", "**Шарт.** 2+2.\n\n## Жавоб\n\n4"),
            ("ru", "**Условие.** 2+2.\n\n## Ответ\n\n4"),
        ):
            out = with_warnings(with_warnings(reply, ["chem"]), ["chem"])
            self.assertEqual(out.count(WARNINGS["chem"][lang]), 1, lang)
            self.assertNotIn(WARNINGS["chem"]["uz"], out)

    def test_no_kinds_no_warning(self):
        from tgsolver.modules.telegram.domain.disclosure import with_warnings

        self.assertEqual(with_warnings("x", []), "x")
