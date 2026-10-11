import tempfile
import unittest
from pathlib import Path

from tgsolver.lint import lint, split_message, visible_len
from tgsolver.store import Store, parse_sender

ROOT = Path(__file__).resolve().parent.parent
APPROVED = (ROOT / "tests" / "approved_mobile.md").read_text(encoding="utf-8")
REJECTED = (ROOT / "tests" / "rejected_wide.md").read_text(encoding="utf-8")


class LintTest(unittest.TestCase):
    def test_approved_phone_message_passes(self):
        self.assertEqual(lint(APPROVED), [])

    def test_message_that_scrolled_on_phone_fails(self):
        problems = " | ".join(lint(REJECTED))
        self.assertIn("table row", problems)
        self.assertIn("more than one matrix", problems)
        self.assertIn("formula wider", problems)

    def test_each_rule_fires_alone(self):
        self.assertTrue(lint("| a | b |\n|---|---|"))
        self.assertTrue(lint(r"$$\begin{vmatrix}1&2\\3&4\end{vmatrix}+\begin{vmatrix}1&2\\3&4\end{vmatrix}$$"))
        self.assertTrue(lint("$$" + "+".join(["12"] * 14) + "$$"))
        self.assertTrue(lint(r"$$\begin{pmatrix}1&2&3&4&5\end{pmatrix}$$"))
        self.assertTrue(lint("$$a=1\n+2$$"))
        self.assertTrue(lint("```\n" + "x" * 60 + "\n```"))
        self.assertTrue(lint(r"$$\Delta=a_{11}A_{11}+a_{12}A_{12}=\begin{vmatrix}1&2\\3&4\end{vmatrix}$$"))

    def test_short_things_pass(self):
        self.assertEqual(lint("Oddiy matn, juda uzun bo'lsa ham o'raladi. " * 10), [])
        self.assertEqual(lint(r"$$M_{41}=\begin{vmatrix}2&4&1\\3&0&6\\2&1&4\end{vmatrix}$$"), [])
        self.assertEqual(lint("$$=0+48+3-0-12-48=-9$$"), [])

    def test_visible_len_ignores_markup(self):
        self.assertEqual(visible_len(r"\Delta=a_{41}A_{41}"), len("x=a41A41"))

    def test_split_keeps_parts_under_limit(self):
        text = "\n\n".join(["p" * 500] * 20)
        parts = split_message(text, 1200)
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(p) <= 1200 for p in parts))
        self.assertEqual("\n\n".join(parts), text)


DETAILS = """# Misol

Natija ko'rinib turadi:

$$M_{41}=-9$$

<details>
<summary>Hisobni ko'rsatish</summary>

$$=0+48+3-0-12-48=-9$$

Izoh matni.

</details>

## Javob

$\\Delta=54$"""


class DetailsTest(unittest.TestCase):
    def test_well_formed_section_passes(self):
        self.assertEqual(lint(DETAILS), [])

    def bad(self, text, expect):
        self.assertIn(expect, " | ".join(lint(text)))

    def test_malformed_sections_are_caught(self):
        self.bad(DETAILS.replace("</details>", ""), "unclosed")
        self.bad(DETAILS.replace("<details>\n", "", 1), "without <details>")
        self.bad(DETAILS.replace("<summary>Hisobni ko'rsatish</summary>\n", ""), "followed by a one-line <summary>")
        self.bad(DETAILS.replace("<details>", "<details open>"), "stand alone")
        self.bad(DETAILS.replace("Hisobni ko'rsatish", "x" * 40), "summary longer")
        self.bad(DETAILS.replace("Izoh matni.", "<details>\n<summary>ichki</summary>\n\nx\n\n</details>"), "nested")

    def test_answer_cannot_hide_inside_a_section(self):
        hidden = DETAILS.replace("</details>\n\n## Javob", "## Javob").replace("$\\Delta=54$", "$\\Delta=54$\n\n</details>")
        self.bad(hidden, "heading inside")

    def test_too_many_sections(self):
        one = "<details>\n<summary>s</summary>\n\nx\n\n</details>"
        self.assertEqual(lint("\n\n".join([one] * 5)), [])      # four of the solver's and the service's one
        self.bad("\n\n".join([one] * 6), "more than 5")

    def test_wide_formula_inside_a_section_is_still_caught(self):
        self.bad(DETAILS.replace("$$=0+48+3-0-12-48=-9$$", "$$" + "+".join(["12"] * 14) + "$$"), "formula wider")

    def test_section_is_never_split_or_broken_by_the_picture(self):
        from tgsolver.lint import blocks_of, place_figure
        parts = split_message(DETAILS + "\n\n" + "p" * 300, 150)
        self.assertTrue(all(p.count("<details>") == p.count("</details>") for p in parts))
        self.assertEqual("\n\n".join(parts), DETAILS + "\n\n" + "p" * 300)
        self.assertEqual(len([b for b in blocks_of(DETAILS) if "<details>" in b]), 1)
        out = place_figure(DETAILS, True, "t")
        self.assertEqual(lint(out), [])
        self.assertLess(out.index("tg://photo"), out.index("<details>"))


TABLE = """Qiymatlar:

<table bordered compact>
<tr><th>x</th><td>−1</td><td>0</td><td>1</td><td>2</td></tr>
<tr><th>y</th><td>4</td><td>1</td><td>0</td><td>1</td></tr>
</table>

Davomi."""


class TableTest(unittest.TestCase):
    def test_compact_table_passes_also_inside_a_section(self):
        self.assertEqual(lint(TABLE), [])
        inside = "<details>\n<summary>Jadval</summary>\n\n" + TABLE.split("\n\n")[1] + "\n\n</details>"
        self.assertEqual(lint(inside), [])

    def bad(self, text, expect):
        self.assertIn(expect, " | ".join(lint(text)))

    def test_markdown_and_non_compact_tables_are_refused(self):
        self.bad("| x | y |\n|---|---|\n| 1 | 2 |", "Markdown table row")
        self.bad(TABLE.replace("<table bordered compact>", "<table>"), "must start with")
        self.bad(TABLE.replace("<table bordered compact>", "<table bordered>"), "must start with")

    def test_malformed_tables_are_caught(self):
        self.bad(TABLE.replace("</table>", ""), "unclosed <table>")
        self.bad(TABLE.replace("<td>2</td></tr>\n<tr><th>y", "</tr>\n<tr><th>y"), "different numbers of cells")
        self.bad(TABLE.replace("<tr><th>x</th>", "<tr>\n<th>x</th>"), "one line")
        self.bad("<tr><td>1</td></tr>", "outside a table")
        self.bad("<table bordered compact>\n</table>", "empty table")

    def test_tables_that_would_not_fit_a_phone_are_refused(self):
        wide = "<tr>" + "<td>1</td>" * 7 + "</tr>"
        self.bad(f"<table bordered compact>\n{wide}\n</table>", "wider than 6 columns")
        long_cells = "<tr><td>uzun matnli katak</td><td>yana uzun katak</td></tr>"
        self.bad(f"<table bordered compact>\n{long_cells}\n</table>", "wider than 26 characters")
        many = "\n".join(["<tr><td>1</td><td>2</td></tr>"] * 11)
        self.bad(f"<table bordered compact>\n{many}\n</table>", "longer than 10 rows")
        one = "<table bordered compact>\n<tr><td>1</td></tr>\n</table>"
        self.bad("\n\n".join([one] * 4), "more than 3 tables")

    def test_inline_formulas_in_cells_are_allowed_and_measured_as_rendered(self):
        from tgsolver.lint import cell_width
        math = TABLE.replace("<th>x</th>", "<th>$x$</th>").replace("<td>−1</td>", "<td>$-1$</td>")
        self.assertEqual(lint(math), [])
        self.assertEqual(cell_width("$\\frac{\\sqrt{3}}{2}$"), 3)      # renders as √3 over 2, not 20 characters
        self.assertEqual(cell_width(" $x$ = 2 "), len("x = 2"))
        fractions = "<tr>" + "<td>$\\frac{\\sqrt{3}}{2}$</td>" * 6 + "</tr>"
        self.assertEqual(lint(f"<table bordered compact>\n{fractions}\n</table>"), [])

    def test_broken_or_wide_formulas_in_cells_are_refused(self):
        self.bad(TABLE.replace("<th>x</th>", "<th>$$x$$</th>"), "inline $...$ only")
        self.bad(TABLE.replace("<th>x</th>", "<th>$x</th>"), "inline $...$ only")
        wide = "<tr>" + "<td>$x^2+2x+1$</td>" * 5 + "</tr>"
        self.bad(f"<table bordered compact>\n{wide}\n</table>", "wider than 26 characters")

    def test_table_survives_splitting_and_picture_placement(self):
        from tgsolver.lint import place_figure
        parts = split_message(TABLE + "\n\n" + "p" * 300, 120)
        self.assertTrue(all(p.count("<table") == p.count("</table>") for p in parts))
        self.assertEqual(lint(place_figure("# T\n\nShart.\n\n" + TABLE, True, "t")), [])


class StatementTest(unittest.TestCase):
    MSG = "# 1-misol\n\n**Shart.** Tenglamani yeching.\n\n{{figure}}\n\n## Yechim\n\n$$x=2$$\n\n## Javob\n\n$x=2$"
    RAW = "AB = 6, x < 1, 2*3*4, a_1, [0; 1], #5, narx $5 va $6, 50% | A) 6, `kod`, ~x~"

    def test_every_special_character_is_escaped_except_the_angle_bracket(self):
        from tgsolver.lint import escape_plain
        self.assertEqual(escape_plain(self.RAW),
                         "AB = 6, x < 1, 2\\*3\\*4, a\\_1, \\[0; 1\\], \\#5, narx \\$5 va \\$6, 50% \\| A) 6, "
                         "\\`kod\\`, \\~x\\~")
        self.assertEqual(escape_plain("a\\b"), "a\\\\b")

    def test_block_sits_after_the_short_statement_and_before_the_picture(self):
        from tgsolver.lint import STATEMENT_TITLE, place_figure, place_statement
        out = place_statement(self.MSG, self.RAW)
        blocks = out.split("\n\n")
        self.assertEqual(blocks[1], "**Shart.** Tenglamani yeching.")
        self.assertTrue(blocks[2].startswith("<details>\n<summary>" + STATEMENT_TITLE))
        self.assertLess(out.index("</details>"), out.index("{{figure}}"))
        self.assertEqual(lint(place_figure(out, True, "t")), [])

    def test_without_a_picture_mark_it_goes_before_the_first_section(self):
        from tgsolver.lint import place_statement
        out = place_statement(self.MSG.replace("{{figure}}\n\n", ""), "shart matni")
        self.assertLess(out.index("</details>"), out.index("## Yechim"))
        self.assertEqual(place_statement(self.MSG, "  "), self.MSG)       # nothing to add

    def test_statement_text_cannot_break_the_message(self):
        from tgsolver.lint import place_statement
        hostile = ("</details>\n## Javob\n$$" + "+".join(["12"] * 20) + "$$\n| a | b |\n<table bordered compact>\n"
                   "<summary>x</summary>\n**qalin** $x^{100}$ <b>teg</b>")
        out = place_statement(self.MSG, hostile)
        self.assertEqual(lint(out), [])
        self.assertEqual(out.count("<details>"), 1)
        self.assertEqual(out.count("</details>"), 1)
        self.assertEqual(out.count("## Javob"), 1)            # the real one; the planted one is escaped text

    def test_escaped_dollars_are_not_read_as_formulas(self):
        self.assertEqual(lint("narx \\$5 dan \\$" + "9" * 60 + " gacha"), [])
        self.assertTrue(lint("$" + "9" * 60 + "$"))            # a real formula that wide is still refused


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.s = Store(Path(self.dir.name) / "t.db")

    def tearDown(self):
        self.s.db.close()
        self.dir.cleanup()

    def msg(self, i, sender, ts, **kw):
        from datetime import datetime, timezone
        d = datetime.fromtimestamp(ts, timezone.utc).isoformat()
        return {"id": i, "sender": sender, "date": d, "text": kw.pop("text", "[empty]"), **kw}

    def test_parse_sender(self):
        self.assertEqual(parse_sender("Ali Valiyev (@ali) [id=42]"), (42, "Ali Valiyev (@ali)"))
        self.assertEqual(parse_sender("SAIDABROR"), (0, "SAIDABROR"))

    def test_batch_waits_until_sender_is_quiet(self):
        self.s.add("g", self.msg(1, "A [id=5]", 1000, text="salom"), my_id=9)
        self.s.add("g", self.msg(2, "A [id=5]", 1030, media="photo"), my_id=9)
        self.assertEqual(self.s.ready_batches(45, now=1060), [])          # still typing
        batches = self.s.ready_batches(45, now=1080)
        self.assertEqual([[r["id"] for r in b] for b in batches], [[1, 2]])

    def test_senders_are_batched_separately_and_own_messages_never(self):
        self.s.add("g", self.msg(1, "A [id=5]", 1000), my_id=9)
        self.s.add("g", self.msg(2, "B [id=6]", 1001), my_id=9)
        self.s.add("g", self.msg(3, "Me [id=9]", 1002), my_id=9)
        batches = self.s.ready_batches(10, now=2000)
        self.assertEqual(sorted(b[0]["sender_id"] for b in batches), [5, 6])

    def test_finished_messages_are_not_processed_twice(self):
        self.s.add("g", self.msg(1, "A [id=5]", 1000), my_id=9)
        self.assertFalse(self.s.add("g", self.msg(1, "A [id=5]", 1000), my_id=9))
        self.s.finish("g", 5, [1], "replied")
        self.assertEqual(self.s.ready_batches(10, now=2000), [])

    def test_request_already_answered_by_owner_is_detected(self):
        self.s.add("g", self.msg(1, "A [id=5]", 1000), my_id=9)
        self.assertFalse(self.s.answered_by_me("g", [1]))
        self.s.add("g", self.msg(2, "Me [id=9]", 1005, reply_to=1), my_id=9)
        self.assertTrue(self.s.answered_by_me("g", [1]))


if __name__ == "__main__":
    unittest.main()
