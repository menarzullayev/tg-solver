"""Deterministic layout autofix: it must shorten wide formulas without ever changing a value."""

import re
from pathlib import Path

import pytest

from tgsolver.modules.checks.domain.autofix import (
    _norm,
    autofix,
    autofix_stats,
    join_multiline_blocks,
    lift_inline,
    split_formula,
)
from tgsolver.modules.checks.domain.lint import lint_reply, visible_len

HERE = Path(__file__).resolve().parent
WIDE = r"x_1 = 3 + 4 + 5 + 6 + 7 + 8 + 9 + 10 + 11 + 12 = 75 \approx 74.9 \Rightarrow x = 7.5 \Rightarrow y = 15"
STATEMENT = "**Shart.** Hisoblang.\n\n"


def kinds(problems):
    return {re.sub(r"line \d+: ", "", x).split(":")[0][:45] for x in problems}


def no_new_problems(text):
    new, _ = autofix(text)
    before, after = lint_reply(text, "uz"), lint_reply(new, "uz")
    assert len(after) <= len(before), (before, after)
    assert kinds(after) <= kinds(before), (before, after)
    assert autofix(new)[0] == new  # idempotent
    return new


# ---- the 11 tests of the source module ----
def test_wide_display_formula_is_split_and_every_piece_fits():
    pieces = split_formula(WIDE)
    assert pieces and len(pieces) > 1
    assert all(visible_len(p) <= 30 for p in pieces)


def test_nothing_lost_nothing_added():
    assert _norm("".join(split_formula(WIDE))) == _norm(WIDE)


def test_short_formula_untouched():
    assert split_formula("a+b=c") is None


def test_matrix_is_never_cut():
    assert split_formula(r"\begin{vmatrix} " + "1 & 2 \\\\ 3 & 4 " * 6 + r"\end{vmatrix}") is None


def test_no_cut_inside_braces_or_left_right():
    body = r"\frac{aaaaaaaaaa = bbbbbbbbbb}{cccccccccc = dddddddddd} + \left(eeeeeeeeee = ffffffffff\right) = g"
    for p in split_formula(body) or []:
        assert p.count("{") == p.count("}")
        assert p.count(r"\left") == p.count(r"\right")


def test_spacing_command_never_dangles_before_closing_dollars():
    body = r"(\pm1,\pm8),\ (\pm8,\pm1),\ (\pm4,\pm7),\ (\pm7,\pm4)"
    pieces = split_formula(body)
    assert pieces
    for p in pieces:
        assert len(re.search(r"\\*$", p).group(0)) % 2 == 0, p
    fixed, _ = autofix(STATEMENT + "$$" + body + "$$")
    assert lint_reply(fixed, "uz") == []
    assert not re.search(r"\\\$\$", fixed)


def test_unbreakable_formula_returns_none():
    assert split_formula(r"\sqrt{" + "a" * 60 + "}") is None


def test_clean_text_is_a_no_op():
    t = "**Shart.** $x^2=4$\n\n$$x=\\pm2$$"
    assert autofix(t) == (t, [])


def test_long_inline_formula_is_lifted_to_display():
    fixed, ch = autofix(f"Demak ${WIDE}$ bo'ladi.")
    assert ch
    assert f"${WIDE}$" not in fixed.replace("$$", "")
    assert all(visible_len(m) <= 30 for m in re.findall(r"\$\$(.+?)\$\$", fixed))


def test_multiline_block_is_joined():
    assert autofix("$$\nx=1\n$$")[0] == "$$x=1$$"


def test_words_and_numbers_preserved():
    t = f"Natija: ${WIDE}$ shuning uchun 42 va 41.9."
    fixed, _ = autofix(t)
    digits = lambda s: re.findall(r"\d+(?:\.\d+)?", s)
    assert digits(fixed) == digits(t)


# ---- negative tests ----
def test_unbalanced_dollars_input_unchanged():
    t = f"**Shart.** x\n\n$${WIDE}\n\nQolgan matn $$a=1$$ $$"
    assert autofix(t) == (t, [])
    t2 = f"Matn\n\n$${WIDE}$$ va $$ yana"
    assert autofix(t2) == (t2, [])


def test_escaped_dollar_is_not_a_formula():
    t = r"Narxi 5\$ va 7\$ bo'lsa, jami 12\$ ni tashkil qiladi, ya'ni ancha kam pul."
    assert autofix(t) == (t, [])


def test_currency_prose_between_dollars_is_not_lifted():
    t = "Narxi 5$ edi, keyin bozorda hammasi qimmatlashib ketdi va endi 7$ bo'ldi."
    assert autofix(t) == (t, [])


def test_formula_in_heading_untouched():
    t = f"## Natija ${WIDE}$\n\n$${WIDE}$$ \n"
    fixed, _ = autofix(t.split("\n\n")[0])
    assert fixed == t.split("\n\n")[0]


def test_formula_in_markdown_table_untouched():
    t = f"| Minor | Hisob |\n|---|---|\n| $M$ | ${WIDE}$ |"
    assert autofix(t) == (t, [])


def test_formula_in_html_table_untouched():
    t = f"<table bordered compact>\n<tr><td>${WIDE}$</td></tr>\n</table>"
    assert autofix(t) == (t, [])


def test_formula_in_code_fence_untouched():
    t = f"Kod:\n\n```\n$${WIDE}$$\n${WIDE}$\n$$\nx\n$$\n```\n"
    assert autofix(t) == (t, [])


def test_text_around_code_fence_still_fixed():
    t = f"```\n$${WIDE}$$\n```\n\n$${WIDE}$$"
    fixed, ch = autofix(t)
    assert ch and fixed.startswith(f"```\n$${WIDE}$$\n```\n\n$$")
    assert len(fixed) > len(t)


def test_matrices_untouched():
    mat = r"\Delta=\begin{vmatrix}-1&2&4&1\\2&3&0&6\\2&2&1&4\\3&1&2&-1\end{vmatrix}+" + "1+" * 15
    for t in (f"$${mat}$$", f"Demak ${mat}$ ekan."):
        assert autofix(t) == (t, [])


def test_display_sharing_line_with_text_untouched():
    t = f"Natija $${WIDE}$$ \u2705"
    assert autofix(t) == (t, [])


def test_unsplittable_inline_stays_inline():
    t = r"Qiymat $\sqrt{" + "a" * 60 + r"}$ bo'ladi."
    assert autofix(t) == (t, [])


def test_join_does_not_merge_blocks_containing_dollars():
    t = "$$\nx=1\n$$y$$\n$$"
    assert join_multiline_blocks(t) == t


def test_idempotent_on_wide_inputs():
    for t in (f"Demak ${WIDE}$ bo'ladi.", f"$${WIDE}$$", "$$\nx=1\n$$", f"a ${WIDE}$ b ${WIDE}$ c"):
        once, _ = autofix(t)
        assert autofix(once) == (once, [])


def test_blocks_stay_separate_paragraphs_for_the_handwriting_renderer():
    from tgsolver.modules.drawing.infrastructure import handwrite

    fixed, _ = autofix(f"$${WIDE}$$")
    kinds_ = [k for k, _ in handwrite.blocks(fixed)]
    assert kinds_ and set(kinds_) == {"display"} and len(kinds_) > 1
    for _, tex in handwrite.blocks(fixed):
        assert "$" not in tex and visible_len(tex) <= 30


def test_lift_inline_counts_and_keeps_text():
    out, n = lift_inline(f"Avval ${WIDE}$, keyin gap.")
    assert (
        n == 1
        and out.startswith("Avval\n\n$$")
        and out.endswith("\n\ngap.".replace("gap.", "keyin gap."))
    )


# ---- stats helper ----
def test_autofix_stats():
    s = autofix_stats(["a", "b"], [], ["split"])
    assert s == {
        "lint_failed_before": 1,
        "fixed_by_autofix": 1,
        "still_failing": 0,
        "problems_before": 2,
        "problems_after": 0,
        "changes": 1,
    }
    s = autofix_stats(["a"], ["a"], [])
    assert (s["lint_failed_before"], s["fixed_by_autofix"], s["still_failing"]) == (1, 0, 1)
    s = autofix_stats([], [], [])
    assert (s["lint_failed_before"], s["fixed_by_autofix"], s["still_failing"]) == (0, 0, 0)
    assert autofix_stats(None, None, None)["problems_before"] == 0


def test_autofix_fixes_and_stats_integration():
    text = STATEMENT + f"${WIDE}$"
    before = lint_reply(text, "uz")
    fixed, ch = autofix(text)
    after = lint_reply(fixed, "uz")
    assert before and not after
    assert autofix_stats(before, after, ch)["fixed_by_autofix"] == 1


# ---- no new lint problems on the repo samples and on reply fixtures ----
@pytest.mark.parametrize("name", ["approved_mobile.md", "rejected_wide.md"])
def test_no_new_problems_on_samples(name):
    text = (HERE / name).read_text(encoding="utf-8")
    no_new_problems(text)
    # per paragraph too: every sample block on its own
    for block in text.split("\n\n"):
        no_new_problems(block)


def test_approved_sample_is_not_modified():
    text = (HERE / "approved_mobile.md").read_text(encoding="utf-8")
    assert autofix(text) == (text, [])


FIXTURES = [
    STATEMENT + "$$x_1 = 3 + 4 + 5 + 6 + 7 + 8 + 9 + 10 + 11 + 12 = 75$$\n\n**Javob:** $75$",
    STATEMENT
    + "Yechish:\n\n$$S = \\frac{a_1 + a_n}{2} \\cdot n = \\frac{2 + 98}{2} \\cdot 49 = 2450$$\n\n**Javob:** $2450$",
    STATEMENT
    + "$$\n\\int_0^1 x^2 dx = \\frac{x^3}{3}\\Big|_0^1 = \\frac{1}{3} - 0 = \\frac{1}{3}\n$$\n\n**Javob:** $\\frac13$",
    STATEMENT + "Demak $a^2+b^2+c^2+d^2+e^2+f^2+g^2+h^2+i^2 = 100$ ekan.\n\n**Javob:** $100$",
    STATEMENT
    + "$$D = b^2 - 4ac = 25 - 4 \\cdot 1 \\cdot 6 = 25 - 24 = 1 > 0$$\n\n$$x_{1,2} = \\frac{-b \\pm \\sqrt{D}}{2a} = \\frac{5 \\pm 1}{2}$$",
    STATEMENT + "- Birinchi: $1+2+3+4+5+6+7+8+9+10+11+12 = 78$ chiqdi.\n- Ikkinchi: $x=2$",
    STATEMENT
    + "## Yechim\n\n$$(\\pm1,\\pm8),\\ (\\pm8,\\pm1),\\ (\\pm4,\\pm7),\\ (\\pm7,\\pm4)$$\n\n**Javob:** to'rtta juft",
    STATEMENT
    + "$$\\sin^2 x + \\cos^2 x = 1 \\Rightarrow \\sin^2 x = 1 - \\cos^2 x \\Rightarrow \\sin x = \\pm\\sqrt{1-\\cos^2 x}$$",
    STATEMENT
    + "$$f'(x) = 3x^2 - 12x + 9 = 3(x^2 - 4x + 3) = 3(x-1)(x-3)$$\n\n$$f'(x)=0 \\Rightarrow x=1, x=3$$",
    STATEMENT + "$$\\lim_{x\\to 0} \\frac{\\sin x}{x} = 1$$\n\nBu birinchi ajoyib limit.",
    STATEMENT
    + "<details>\n<summary>Batafsil</summary>\n\n$$a_1 + a_2 + a_3 + a_4 + a_5 + a_6 + a_7 + a_8 + a_9 = 45$$\n\n</details>\n\n**Javob:** $45$",
    STATEMENT
    + "```\nx = 3 + 4 + 5 + 6 + 7 + 8 + 9 + 10 + 11 + 12 + 13\n```\n\n$$x = 3 + 4 + 5 + 6 + 7 + 8 + 9 + 10 + 11 + 12 + 13 = 88$$",
    STATEMENT
    + "<table bordered compact>\n<tr><th>x</th><th>y</th></tr>\n<tr><td>1</td><td>2</td></tr>\n</table>\n\n$$y = 2x + 3 = 2 \\cdot 5 + 3 = 13 = 12 + 1 = 13$$",
    STATEMENT
    + "$$\\Delta=\\begin{vmatrix}1&2&3\\\\4&5&6\\\\7&8&9\\end{vmatrix}=0$$\n\nUchta qatorli determinant.",
    STATEMENT + "Narxi 5$ edi, endi esa 7$ bo'ldi. Farqi $2$ dollar.\n\n$$7-5=2$$",
    STATEMENT
    + "$$P = 2(a+b) = 2(12.5 + 7.5) = 2 \\cdot 20 = 40 \\text{ sm}$$\n\n**Javob:** $40$ sm",
    STATEMENT
    + "$$v = v_0 + at = 5 + 2 \\cdot 10 = 25 \\ \\text{m/s}$$\n\n$$s = v_0 t + \\frac{at^2}{2} = 5\\cdot10 + \\frac{2\\cdot100}{2} = 150$$",
    STATEMENT
    + "$\\sum_{k=1}^{n} k = \\frac{n(n+1)}{2}$ formulasidan $\\sum_{k=1}^{100} k = \\frac{100\\cdot101}{2} = 5050$ kelib chiqadi.",
    STATEMENT + "$$A = \\{1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18\\}$$",
    STATEMENT
    + "$$\\frac{1}{2} + \\frac{1}{3} + \\frac{1}{4} + \\frac{1}{5} + \\frac{1}{6} = \\frac{87}{60} = 1.45$$",
    STATEMENT
    + "$$x^2 - 5x + 6 \\le 0 \\Leftrightarrow (x-2)(x-3) \\le 0 \\Leftrightarrow 2 \\le x \\le 3$$",
    STATEMENT
    + "> Eslatma: $a=1$\n\n$$\\begin{cases} x + y = 10 \\\\ x - y = 2 \\end{cases} \\Rightarrow x = 6, y = 4$$",
    STATEMENT
    + "$$\n\\log_2 8 + \\log_2 4 + \\log_2 2 + \\log_2 1 = 3 + 2 + 1 + 0 = 6\n$$\n\n**Javob:** $6$",
    STATEMENT + "Matn \\$ belgisi bilan: $$a + b + c + d + e + f + g + h + i + j + k + l = 12$$",
]


@pytest.mark.parametrize("i", range(len(FIXTURES)))
def test_no_new_problems_on_reply_fixtures(i):
    no_new_problems(FIXTURES[i])


def test_fixtures_count_and_some_are_actually_fixed():
    assert len(FIXTURES) >= 20
    assert sum(1 for t in FIXTURES if autofix(t)[1]) >= 5
    fixed_clean = sum(
        1 for t in FIXTURES if lint_reply(t, "uz") and not lint_reply(autofix(t)[0], "uz")
    )
    assert fixed_clean >= 5
