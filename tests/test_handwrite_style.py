"""DECISION-009: sepia paper, ++formula++ / !!warning!! tags, the cap on marks, the open notebook."""

import tempfile
import unittest
import unittest.mock
from pathlib import Path

from PIL import Image

from tgsolver.modules.drawing.infrastructure import handwrite as hw
from tgsolver.modules.telegram.domain import recent_format
from tgsolver.modules.telegram.infrastructure import recent

SHORT = (
    "# 1-masala\n\n**Shart.** Soddalashtiring: 2+3.\n\n**1. Hisob.** ++Qo'shish qoidasi++ bo'yicha:\n\n$$2+3=5$$\n\n"
    "Demak, ==5== chiqadi.\n\n!!Diqqat: ishorani tekshiring.!!\n\n## Javob\n\n5\n"
)


def long_markdown(steps=60):
    body = "\n\n".join(
        f"**{i}. Qadam.** Hisoblaymiz:\n\n$$a_{{{i}}}={i}\\cdot{i}={i * i}$$"
        for i in range(1, steps)
    )
    return f"# Uzun\n\n**Shart.** Hisoblang.\n\n{body}\n\n## Javob\n\n42\n"


class TagsTest(unittest.TestCase):
    def test_strip_tags_removes_all_three(self):
        self.assertEqual(
            hw.strip_tags("Demak, ==$x=1$==. ++Pifagor++ !!Diqqat!!"),
            "Demak, $x=1$. Pifagor Diqqat",
        )

    def test_code_and_exclamations_are_not_tags(self):
        for text in (
            "i++ and j++ in a loop",
            "C++ va Java++",
            "Ajoyib!! zo'r",
            "a ++ b ++ c",
            "Wow!!",
            "x!! y!!",
        ):
            self.assertEqual(hw.strip_tags(text), text, text)

    def test_tags_must_start_at_a_word(self):
        self.assertEqual(
            hw.strip_tags("(++Avogadro++)"), "(Avogadro)"
        )  # after "(" is fine: not a word character
        self.assertEqual(hw.strip_tags("n++m++"), "n++m++")  # inside a word it is code

    def test_boxes_carry_the_kind_and_one_id_per_tag(self):
        hw._setup()
        with hw.paper("sepia"):
            page = hw.Page()
            self.addCleanup(hw.plt.close, page.fig)
            boxes = hw.inline_boxes(page, "bir ==ikki uch== ++to'rt++ !!besh!! olti", 10)
        kinds = [(b.s, b.deco) for b in boxes if b.s]
        self.assertEqual(
            kinds,
            [
                ("bir", None),
                ("ikki", "result"),
                ("uch", "result"),
                ("to'rt", "formula"),
                ("besh", "warning"),
                ("olti", None),
            ],
        )
        ids = {b.deco_id for b in boxes if b.deco == "result"}
        self.assertEqual(len(ids), 1)
        self.assertEqual(len({b.deco_id for b in boxes if b.deco}), 3)

    def test_a_warning_is_written_in_blue_only_in_the_hand_drawn_style(self):
        hw._setup()
        with hw.paper("sepia"):
            page = hw.Page()
            self.addCleanup(hw.plt.close, page.fig)
            blue = hw.inline_boxes(page, "!!Diqqat!!", 10)[0].colour
        with hw.paper("grid"):
            page2 = hw.Page()
            self.addCleanup(hw.plt.close, page2.fig)
            plain = hw.inline_boxes(page2, "!!Diqqat!!", 10)[0].colour
        self.assertEqual(blue, hw.WARNING)
        self.assertEqual(plain, hw.PALETTES["grid"]["ink"])


class PrepareTest(unittest.TestCase):
    def test_demak_line_gets_a_result_mark_when_the_model_marked_none(self):
        out = hw.ensure_marks("Demak, 0,3 mol filtratda qoladi. Suv o'zgarmaydi: 500,6 g.\n")
        self.assertEqual(out, "Demak, ==0,3 mol filtratda qoladi==. Suv o'zgarmaydi: 500,6 g.\n")

    def test_nothing_is_added_when_the_model_marked_a_result(self):
        text = "Demak, ==5== chiqadi.\n\nDemak, 6 chiqadi.\n"
        self.assertEqual(hw.ensure_marks(text), text)

    def test_only_lines_with_a_number_or_formula_are_marked(self):
        text = "Demak, tenglama yechimga ega.\n"
        self.assertEqual(hw.ensure_marks(text), text)

    def test_quotes_tables_and_displays_are_left_alone(self):
        text = "> Demak, 5 bo'ladi.\n| Demak, 5 | 6 |\n$$Demak, 5$$\n"
        self.assertEqual(hw.ensure_marks(text), text)

    def test_a_line_with_other_tags_is_not_marked_twice(self):
        text = "Demak, ++Pifagor 5++ chiqadi.\n"
        self.assertEqual(hw.ensure_marks(text), text)

    def test_the_statement_becomes_a_quote_and_the_steps_do_not(self):
        out = hw.quote_statement(
            "# T\n\n**Shart.** Birinchi qator.\nIkkinchi qator.\n\n$$x=1$$\n\n**1. Qadam.** Yechamiz.\n"
        )
        self.assertIn("> **Shart.** Birinchi qator.", out)
        self.assertIn("> Ikkinchi qator.", out)
        self.assertIn("\n$$x=1$$\n", out)  # a display formula stays a formula
        self.assertIn("\n**1. Qadam.** Yechamiz.", out)
        self.assertNotIn("> **1.", out)

    def test_every_problem_statement_is_quoted(self):
        # fizika_masalayechim 108057 (2026-12-08): 52 was grey, the statements of 53-55 plain
        out = hw.quote_statement(
            "# T\n\n## 52-masala\n\n**Shart.** Birinchi.\n\nYechamiz: $a=1$.\n\n"
            "## 53-masala\n\n**Shart.** Ikkinchi.\n\nYechamiz: $b=2$.\n"
        )
        self.assertIn("> **Shart.** Birinchi.", out)
        self.assertIn("> **Shart.** Ikkinchi.", out)
        self.assertNotIn("> Yechamiz", out)  # NEGATIVE: the solutions stay plain

    def test_the_answer_frame_holds_a_table(self):
        # TVfizika_group 218529 (2026-12-08): the red frame's right edge cut through the table
        with tempfile.TemporaryDirectory() as d:
            w = hw.Writer(Path(d) / "t", seed=1)
            w.last_right = 0.0
            w.table([["Rezistor", "U, V", "I, A"], ["manba 1 Ω", "7,89", "7,89"]], hw.RED)
            self.assertGreater(w.last_right, hw.LEFT + hw.CELL + 30)

    def test_the_first_solution_paragraph_is_not_quoted_when_the_steps_have_no_marker(self):
        # oliy_matematika_tv 2746453: "Maxrajni ko'paytuvchilarga ajratamiz" came after the Shart and was set in grey
        out = hw.quote_statement(
            "# T\n\n## 1-masala\n\n**Shart.** Qator yig'indisini toping: $S=1$.\n\n"
            "Maxrajni ajratamiz: $4n=1$.\n\n$$a=b$$\n\nDemak, 5.\n"
        )
        self.assertIn("> **Shart.** Qator", out)
        self.assertIn("\nMaxrajni ajratamiz: $4n=1$.", out)
        self.assertNotIn("> Maxrajni", out)
        self.assertIn("\n$$a=b$$\n", out)

    def test_display_formulas_and_options_after_the_shart_stay_with_it(self):
        out = hw.quote_statement(
            "# T\n\n**Shart.** Hisoblang:\n\n$$x^2=4$$\n\nA) 1\n\nB) 2\n\nYechamiz: $x=2$.\n"
        )
        self.assertIn("\n$$x^2=4$$\n", out)  # formulas are never quoted, they stay in place
        self.assertIn("> A) 1", out)
        self.assertIn("> B) 2", out)
        self.assertNotIn("> Yechamiz", out)

    def test_text_without_a_statement_is_unchanged(self):
        self.assertEqual(
            hw.quote_statement("# T\n\n**1. Qadam.** Yechamiz.\n"),
            "# T\n\n**1. Qadam.** Yechamiz.\n",
        )


class PaperContextTest(unittest.TestCase):
    def test_the_context_changes_and_restores_everything(self):
        names = (
            "STYLE",
            "INK",
            "RED",
            "MARK",
            "H",
            "BOTTOM",
            "CELL",
            "TEXT",
            "MIN_LINE",
            "GRAIN",
            "PARA_GAP",
        )
        before = {n: getattr(hw, n) for n in names}
        with hw.paper("sepia", 0.5, 2.0):
            self.assertEqual(hw.STYLE, "sepia")
            self.assertEqual(hw.INK, hw.PALETTES["sepia"]["ink"])
            self.assertAlmostEqual(hw.CELL, before["CELL"] * 0.5)
            self.assertAlmostEqual(hw.H, before["H"] * 2.0)
            self.assertAlmostEqual(hw.BOTTOM - hw.TOP, before["BOTTOM"] - hw.TOP + before["H"])
        self.assertEqual({n: getattr(hw, n) for n in names}, before)

    def test_the_context_restores_after_an_error(self):
        before = (hw.STYLE, hw.CELL)
        with self.assertRaises(RuntimeError):
            with hw.paper("sepia", 0.6, 1.4):
                raise RuntimeError("boom")
        self.assertEqual((hw.STYLE, hw.CELL), before)


class MarksCapTest(unittest.TestCase):
    def test_marks_over_the_cap_are_not_drawn(self):
        md = "# T\n\n" + "\n\n".join(f"Demak, =={i} ta== chiqadi." for i in range(1, 8)) + "\n"
        drawn = []
        real = hw.Text.decorate
        hw.set_layout("a4")
        with (
            tempfile.TemporaryDirectory() as tmp,
            hw.paper("sepia"),
            unittest.mock.patch.object(hw, "MARKS_PER_SPREAD", 3),
            unittest.mock.patch.object(
                hw.Text,
                "decorate",
                lambda self, page, x, cy: (drawn.append(self.deco_id), real(self, page, x, cy)),
            ),
        ):
            hw._render_pages(md, Path(tmp) / "x")
        self.assertEqual(len(set(drawn)), 3)

    def test_the_cap_is_per_spread_not_per_answer(self):
        md = "# T\n\n" + "\n\n".join(f"Demak, =={i} ta== chiqadi." for i in range(1, 6)) + "\n"
        seen = []
        real = hw.Text.allowed
        with (
            tempfile.TemporaryDirectory() as tmp,
            hw.paper("sepia"),
            unittest.mock.patch.object(hw, "MARKS_PER_SPREAD", 2),
            unittest.mock.patch.object(hw, "SPREAD", True),
        ):
            writer = hw.Writer(Path(tmp) / "x", dry=True)
            writer.write(md)
        # one page: everything above the cap of 2 is dropped
        self.assertEqual(sum(len(v) for v in writer.marks.values()), 2)


class RenderTest(unittest.TestCase):
    def setUp(self):
        hw.set_layout("a4")

    def corner(self, path):
        return Image.open(path).convert("RGB").getpixel((3, 3))

    def test_default_render_is_still_the_squared_notebook(self):
        with tempfile.TemporaryDirectory() as tmp:
            pages = hw.render(SHORT, Path(tmp) / "g", date="20.11.2026")
            self.assertEqual(len(pages), 1)
            self.assertEqual(self.corner(pages[0]), (253, 252, 246))  # #fdfcf6
            self.assertEqual(Image.open(pages[0]).size[0], 1240)
            self.assertLess(Image.open(pages[0]).size[1], 1760)

    def test_sepia_page_has_the_aged_paper_and_no_squares(self):
        with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.object(hw, "STYLE", "sepia"):
            pages = hw.render(SHORT, Path(tmp) / "s", date="20.11.2026")
            r, g, b = self.corner(pages[0])
            self.assertTrue(r > g > b and r < 250, (r, g, b))  # brownish, not the cream of the grid

    def test_a_warning_draws_a_blue_bar_in_the_margin(self):
        with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.object(hw, "STYLE", "sepia"):
            page = hw.render(SHORT, Path(tmp) / "w")[0]
            img = Image.open(page).convert("RGB")
            x0, x1 = int(hw.LEFT * 150 / 25.4) - 60, int(hw.LEFT * 150 / 25.4) - 5
            blue = sum(
                1
                for x in range(x0, x1)
                for y in range(img.height)
                if img.getpixel((x, y))[2] > 140 and img.getpixel((x, y))[0] < 90
            )
            self.assertGreater(blue, 30)

    def test_no_warning_no_blue_in_the_margin(self):
        text = SHORT.replace("!!Diqqat: ishorani tekshiring.!!", "Ishorani tekshiring.")
        with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.object(hw, "STYLE", "sepia"):
            img = Image.open(hw.render(text, Path(tmp) / "n")[0]).convert("RGB")
            x0, x1 = int(hw.LEFT * 150 / 25.4) - 60, int(hw.LEFT * 150 / 25.4) - 5
            blue = sum(
                1
                for x in range(x0, x1)
                for y in range(img.height)
                if img.getpixel((x, y))[2] > 140 and img.getpixel((x, y))[0] < 90
            )
            self.assertEqual(blue, 0)

    def test_a_short_answer_is_one_page_even_in_spread_mode(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            unittest.mock.patch.object(hw, "STYLE", "sepia"),
            unittest.mock.patch.object(hw, "SPREAD", True),
        ):
            out = hw.render(SHORT, Path(tmp) / "a")
            self.assertEqual(len(out), 1)
            self.assertEqual(Image.open(out[0]).size[0], 1240)

    def test_a_longer_answer_is_one_picture_of_two_pages(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            unittest.mock.patch.object(hw, "STYLE", "sepia"),
            unittest.mock.patch.object(hw, "SPREAD", True),
        ):
            out = hw.render(long_markdown(34), Path(tmp) / "b")
            self.assertEqual(len(out), 1)
            w, h = Image.open(out[0]).size
            self.assertEqual(w, 2 * 1240)
            self.assertLessEqual(h, 2560)  # Telegram's limit on the long side
            self.assertEqual(
                [p.name for p in Path(tmp).iterdir()], [Path(out[0]).name]
            )  # page files are gone

    def test_an_answer_too_long_for_one_spread_gets_several(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            unittest.mock.patch.object(hw, "STYLE", "sepia"),
            unittest.mock.patch.object(hw, "SPREAD", True),
        ):
            out = hw.render(long_markdown(160), Path(tmp) / "c")
            self.assertGreaterEqual(len(out), 2)
            for p in out[:-1]:
                self.assertEqual(Image.open(p).size[0], 2 * 1240)

    def test_the_ladder_takes_the_largest_font_that_fits(self):
        sizes = []
        real = hw.paper

        def spy(style, scale=1.0, tall=1.0):
            sizes.append(scale)
            return real(style, scale, tall)

        with (
            tempfile.TemporaryDirectory() as tmp,
            unittest.mock.patch.object(hw, "STYLE", "sepia"),
            unittest.mock.patch.object(hw, "SPREAD", True),
            unittest.mock.patch.object(hw, "paper", spy),
        ):
            hw.render(long_markdown(45), Path(tmp) / "d")
        self.assertLess(sizes[-1], 1.0)  # too long for 1.0: a smaller font was needed
        self.assertEqual(sizes[-1], sizes[-2])  # the real render uses the scale that fit
        self.assertEqual(sizes[:-1], sorted(sizes[:-1], reverse=True))  # tried from large to small
        self.assertGreater(len(sizes), 2)

    def test_formula_fallbacks_are_reported_once_in_spread_mode(self):
        md = "# T\n\n$$\\unknowncommand{x}$$\n\nDemak, ==5==.\n"
        before = len(hw.FALLBACKS)
        with (
            tempfile.TemporaryDirectory() as tmp,
            unittest.mock.patch.object(hw, "STYLE", "sepia"),
            unittest.mock.patch.object(hw, "SPREAD", True),
        ):
            hw.render(md, Path(tmp) / "e")
        self.assertLessEqual(len(hw.FALLBACKS) - before, 1)
        del hw.FALLBACKS[before:]

    def test_state_is_restored_after_a_render(self):
        before = (hw.STYLE, hw.CELL, hw.H, hw.INK)
        with (
            tempfile.TemporaryDirectory() as tmp,
            unittest.mock.patch.object(hw, "STYLE", "sepia"),
            unittest.mock.patch.object(hw, "SPREAD", True),
        ):
            hw.render(long_markdown(34), Path(tmp) / "f")
            self.assertEqual((hw.STYLE, hw.CELL, hw.H), ("sepia", before[1], before[2]))
            self.assertEqual(hw.INK, before[3])


class MessageTextTest(unittest.TestCase):
    def test_tags_never_reach_a_message_or_a_caption(self):
        text = "# T\n\nDemak, ==5==. ++Qoida++ !!Diqqat!!\n\n## Javob\n\n==5==\n"
        out = recent_format.unmark(text)
        for tag in ("==", "++", "!!"):
            self.assertNotIn(tag, out)
        self.assertNotIn("==", recent.answer_line(text))


if __name__ == "__main__":
    unittest.main()


class FooterTest(unittest.TestCase):
    """DECISION-010: no date; the AI note shares the signature line; the long note stays out of the picture."""

    def texts(self, markdown, **flags):
        written = []
        real = hw.Writer.save_all

        def spy(writer):
            out = real(writer)
            for page in writer.finished:
                written.append([t.get_text() for t in page.ax.texts])
            return out

        patches = [unittest.mock.patch.object(hw, k, v) for k, v in flags.items()]
        patches.append(unittest.mock.patch.object(hw.Writer, "save_all", spy))
        with tempfile.TemporaryDirectory() as tmp:
            for p in patches:
                p.start()
            try:
                hw.render(markdown, Path(tmp) / "f", date="20.11.2026")
            finally:
                for p in patches:
                    p.stop()
        return written

    def noted(self, lang="uz"):
        from tgsolver.modules.telegram.domain.disclosure import NOTES

        body = {
            "uz": SHORT,
            "uz_cyr": "# Т\n\n**Шарт.** 2+2.\n\n## Жавоб\n\n4\n",
            "ru": "# Т\n\n**Условие.** 2+2.\n\n## Ответ\n\n4\n",
        }[lang]  # the language comes from the whole text
        return body + "\n> " + NOTES[lang] + "\n"

    def test_the_note_moves_into_the_footer_line_of_a_hand_drawn_page(self):
        from tgsolver.modules.telegram.domain.disclosure import FOOTER_NOTES, NOTES

        written = self.texts(self.noted(), STYLE="sepia")[0]
        footer = [t for t in written if FOOTER_NOTES["uz"] in t]
        self.assertEqual(len(footer), 1)
        self.assertTrue(footer[0].endswith(hw.SIGNATURE))

    def test_the_footer_follows_the_language_and_fits_the_page(self):
        from tgsolver.modules.telegram.domain.disclosure import FOOTER_NOTES

        for lang in ("uz_cyr", "ru"):
            written = self.texts(self.noted(lang), STYLE="sepia")[0]
            self.assertTrue(any(FOOTER_NOTES[lang] in t for t in written), lang)

    def test_the_plain_style_keeps_the_closing_quote_and_has_no_footer_note(self):
        from tgsolver.modules.telegram.domain.disclosure import FOOTER_NOTES, NOTES

        written = self.texts(self.noted(), STYLE="grid")[0]
        self.assertIn("topsangiz", " ".join(written))  # the closing quote is drawn word by word
        self.assertFalse(any(FOOTER_NOTES["uz"] in t for t in written))

    def test_a_text_without_the_note_gets_only_the_signature(self):
        from tgsolver.modules.telegram.domain.disclosure import FOOTER_NOTES

        written = self.texts(SHORT, STYLE="sepia")[0]
        self.assertFalse(any(FOOTER_NOTES["uz"] in t for t in written))
        self.assertIn(hw.SIGNATURE, written)

    def test_the_date_can_be_left_off(self):
        date = hw.baseline_dots("20.11.2026")
        self.assertIn(date, self.texts(SHORT, SHOW_DATE=True)[0])
        self.assertNotIn(date, self.texts(SHORT, SHOW_DATE=False)[0])

    def test_the_page_number_takes_the_dates_place_without_it(self):
        spread = {}
        for show in (True, False):
            for total_text in self.texts(long_markdown(34), SHOW_DATE=show):
                self.assertTrue(any("/" in t and t.split("/")[0].isdigit() for t in total_text))

    def test_split_note_leaves_other_texts_alone(self):
        from tgsolver.modules.telegram.domain.disclosure import NOTES, split_note

        body, lang = split_note(self.noted("ru"))
        self.assertEqual(lang, "ru")
        self.assertNotIn(NOTES["ru"], body)
        middle = f"> {NOTES['uz']}\n\nDemak, 5.\n"
        self.assertEqual(split_note(middle)[0], middle)  # only a CLOSING note moves
        self.assertEqual(split_note(SHORT)[0], SHORT)

    def test_footer_note_is_restored_after_a_render(self):
        before = hw.FOOTER_NOTE
        self.texts(self.noted(), STYLE="sepia")
        self.assertEqual(hw.FOOTER_NOTE, before)


class BannerTest(unittest.TestCase):
    """DECISION-010: the assumption and the gate warnings go to the top of the first page."""

    WARN = "> ⚠️ Avtomatik hisob tekshiruvi bir tenglikni tasdiqlay olmadi."

    def test_a_warning_quote_becomes_a_top_paragraph(self):
        out = hw.banner_up("# T\n\nDemak, 5.\n\n" + self.WARN + "\n\n> Yechim AI.\n")
        self.assertTrue(out.startswith("!!Avtomatik hisob tekshiruvi"))
        self.assertNotIn("⚠", out)
        self.assertIn("> Yechim AI.", out)  # the AI note quote stays where it was

    def test_the_assumption_is_labelled_and_leaves_its_place(self):
        out = hw.banner_up("# T\n\n**Taxmin.** x^2 deb o'qildi.\n\n**Shart.** Yeching.\n")
        self.assertTrue(out.startswith("!!Taxmin: x^2 deb o'qildi.!!"))
        self.assertNotIn("**Taxmin.**", out)
        self.assertIn("**Shart.**", out)

    def test_both_share_one_paragraph(self):
        out = hw.banner_up("# T\n\n**Taxmin.** A.\n\nDemak, 5.\n\n" + self.WARN + "\n")
        first = out.split("\n\n")[0]
        self.assertEqual(first.count("!!"), 2)
        self.assertIn("A.", first)
        self.assertIn("Avtomatik", first)

    def test_nothing_changes_without_them(self):
        text = "# T\n\nDemak, 5.\n\n> Yechim AI.\n"
        self.assertEqual(hw.banner_up(text), text)

    def test_exclamations_inside_the_text_cannot_break_the_tag(self):
        out = hw.banner_up("# T\n\n> ⚠️ Diqqat!! xato bo'lishi mumkin.\n")
        self.assertEqual(out.split("\n\n")[0].count("!!"), 2)

    def test_the_banner_is_drawn_blue_with_a_bar_in_the_margin(self):
        text = (
            "# 1-masala\n\n**Shart.** 2+3.\n\nDemak, ==5==.\n\n" + self.WARN + "\n\n## Javob\n\n5\n"
        )
        with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.object(hw, "STYLE", "sepia"):
            img = Image.open(hw.render(text, Path(tmp) / "b")[0]).convert("RGB")
            x0, x1 = int(hw.LEFT * 150 / 25.4) - 60, int(hw.LEFT * 150 / 25.4) - 5
            rows = [
                y
                for y in range(img.height)
                if any(
                    img.getpixel((x, y))[2] > 140 and img.getpixel((x, y))[0] < 90
                    for x in range(x0, x1)
                )
            ]
            self.assertTrue(rows)
            self.assertLess(min(rows), 400)  # at the top of the page, not at the end

    def test_plain_style_leaves_the_warning_quote_at_the_end(self):
        text = "# T\n\nDemak, 5.\n\n" + self.WARN + "\n"
        with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.object(hw, "STYLE", "grid"):
            self.assertEqual(len(hw.render(text, Path(tmp) / "g")), 1)
