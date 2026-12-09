"""Macros that mathtext cannot parse used to make the handwritten page show raw LaTeX, which the pages gate turned into
a draft (5 drafts 2026-11-08..17, among them a correct proof of the Kronecker-Capelli theorem, Milliy_Sertifikat_BMBA
1018468: `\\iff` and `\\lt`)."""

import re

import pytest
from matplotlib.mathtext import MathTextParser

from tgsolver.modules.drawing.infrastructure import handwrite

PARSER = MathTextParser("path")


def parses(tex):
    try:
        PARSER.parse("$" + tex + "$", dpi=72)
        return True
    except Exception:
        return False


@pytest.mark.parametrize(
    "tex, expected",
    [
        (r"A \iff B", r"A \Longleftrightarrow B"),
        (r"A \implies B", r"A \Longrightarrow B"),
        (r"A \impliedby B", r"A \Longleftarrow B"),
        (r"r\lt n", "r< n"),
        (r"r\gt n", "r> n"),
        (r"p \land q \lor \lnot r", r"p \wedge q \vee \neg r"),
        (r"\xrightarrow{x} y", r"\overset{x}{\longrightarrow} y"),
        (r"\buildrel\frown\over{KM}", r"\overset{\frown}{KM}"),
        (r"\buildrel\frown\over KM", r"\overset{\frown}{K}M"),
        (r"A^{\mathrm T}", r"A^{\mathrm{T}}"),
        (r"\textbf{x}", r"\mathbf{x}"),
        (r"a\hspace{1em}b", r"a\ b"),
    ],
)
def test_normalize_rewrites_the_macro(tex, expected):
    assert handwrite.normalize(tex) == expected


@pytest.mark.parametrize(
    "tex",
    [
        r"\iff \mathrm{rang}A=\mathrm{rang}\overline{A}",
        r"r\lt n",
        r"r\gt n",
        r"A \implies B",
        r"A \impliedby B",
        r"p \land q \lor \lnot r",
        r"\xrightarrow{x} y",
        r"\buildrel\frown\over{KM}=\dfrac{2\pi\cdot2}{4}=\pi",
        r"A^{\mathrm T}",
        r"\textbf{x}",
        r"a\hspace{1em}b",
        r"\mathbf T",
        r"55\ldots59\equiv559\pmod 7",
        r"x_{n+1}=x_n\left(1-\dfrac1{2^{n+1}}\right)",
    ],
)
def test_the_rewritten_formula_parses(tex):
    assert parses(handwrite.normalize(tex)), handwrite.normalize(tex)


@pytest.mark.parametrize(
    "tex", [r"a\ltimes b", r"a\gtrsim b", r"a\landing", r"\lortho", r"\implieso"]
)
def test_longer_macros_that_start_alike_are_left_alone(tex):
    assert handwrite.normalize(tex) == tex


def test_a_real_page_draws_the_proof_formulas_without_raw_latex(tmp_path):
    handwrite.FALLBACKS.clear()
    handwrite.render(
        "# Isbot\n\n$\\iff \\mathrm{rang}A=\\mathrm{rang}\\overline{A}$ va $r\\lt n$.\n",
        str(tmp_path / "p"),
    )
    assert handwrite.FALLBACKS == []


def test_the_gate_still_catches_a_macro_nobody_knows(tmp_path):
    """The page falls back to plain text for a formula mathtext cannot parse, so the pages gate keeps working."""
    handwrite.FALLBACKS.clear()
    handwrite.render("# Isbot\n\n$\\unheardofmacro{x}$\n", str(tmp_path / "p"))
    assert handwrite.FALLBACKS and re.search(r"unheardofmacro", handwrite.FALLBACKS[0])
    handwrite.FALLBACKS.clear()
