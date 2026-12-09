"""A reply as pages of a squared school notebook, in a handwriting font.

Input is the same Markdown + LaTeX a rich reply uses (headings, paragraphs with $inline$
maths, $$display$$ blocks, <details>, <table bordered compact>, lists, ![figure](tg://photo)).
Matplotlib's mathtext draws the formulas; it has no matrices, so pmatrix/vmatrix are laid
out here cell by cell, and the TeX it does not know is rewritten first (normalize).
"""

import contextlib
import itertools
import logging
import math
import random
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.collections import LineCollection
from matplotlib.patches import Ellipse

# Prose: MV Boli (owner's choice of 2026-11-10 from the prototype page, over Patrick Hand of 2026-11-04).
# MV Boli has no Cyrillic, so Cyrillic letters come from Comic Sans MS (chosen the same day); Comic Sans
# lacks қ ғ ҳ, which fall through to DejaVu Sans as before. Formulas stay in Segoe Print (2026-11-05):
# a handwriting t reads as + in a formula. All three are Windows fonts, not bundled: without them the
# bundled Patrick Hand (SIL OFL, assets/fonts) is used, as it was until 2026-11-10.
# parents[4] is the repository root: this file sits four levels below it
BUNDLED = Path(__file__).resolve().parents[4] / "assets" / "fonts" / "PatrickHand-Regular.ttf"
WINDOWS_FONTS = Path(r"C:\Windows\Fonts")
FONT = WINDOWS_FONTS / "mvboli.ttf"
CYRILLIC_FONT = WINDOWS_FONTS / "comic.ttf"
MATH_FONT = WINDOWS_FONTS / "segoepr.ttf"
PUNCTUATION = {".", ",", ":", ";", ")", "!", "?", "․"}  # ․: the baseline dot MV Boli's "." becomes
INLINE_MATH_SCALE = 0.88  # Segoe Print runs wider than the prose font at the same size (kept for MV Boli, 2026-11-10)
INK, RED, GRID, MARGIN = "#1d3f8f", "#c62828", "#a9c8e8", "#e57373"
SIGNATURE = "@menarzullayev"  # config "page_signature" overrides it; "" draws none
# signature and page numbers: #8a94a3 was 2.98:1 on the paper, below even the 3:1 for large text;
# #66707d is 4.89:1 (WCAG AA), measured on the prototype page of 2026-11-10
SIGNATURE_INK, TELEGRAM_BLUE = "#66707d", "#2aabee"
QUOTE_INK, QUOTE = "#5f6b7a", 13  # the closing note: grey and smaller than the solution
CELL, W, H = 5.0, 210.0, 297.0  # mm
LEFT, RIGHT, TOP, BOTTOM = 12.0, 180.0, 10.0, 285.0
# page sizes (mm): W, H, LEFT, RIGHT, TOP, BOTTOM. The fonts keep their size in points, so on a phone,
# where a page is shown as wide as the screen, a narrower page reads larger (prototypes of 2026-11-09)
LAYOUTS = {
    "a4": (210.0, 297.0, 12.0, 180.0, 10.0, 285.0),
    "a5": (150.0, 212.0, 10.0, 125.0, 10.0, 200.0),
    "phone": (125.0, 222.0, 8.0, 108.0, 10.0, 210.0),
}
LAYOUT = "a4"
MARK = "#c8f0b4"  # the green marker over a key result
PAGE_NUMBERS = True  # "1/3" in the corner of every page of a longer answer

# DECISION-009 (2026-11-20): aged paper, hand-drawn marks, open notebook. Off by default; config "page_style" /
# "page_spread" switch them on (service.py), so the squared pages above stay what the module draws on its own.
STYLE = "grid"  # "grid" (squared school notebook) or "sepia" (aged paper)
SPREAD = False  # True: two pages side by side in one picture (an open notebook)
SPREAD_SCALES = (1.0, 0.9, 0.8, 0.7, 0.6)  # font scales tried until the answer fits one spread
SPREAD_FALLBACK = 0.7  # longer than that: several spreads at this scale
SPREAD_TALL = 1.45  # page height / A4: two pages side by side stay within Telegram's 2560 px
MARKS_PER_SPREAD = 8  # hand-drawn marks (not the answer frame) on one open notebook
SHOW_DATE = (
    True  # the date at the top right; the owner dropped it on 2026-11-20 (config "page_date")
)
FOOTER_NOTE = ""  # one line beside the signature (DECISION-010); set per render
RESULT, FORMULA, WARNING = "#7fc96e", "#d9731a", "#1f5fa8"  # marker, underline, warning ink
PALETTES = {
    "grid": {
        "bg": "#fdfcf6",
        "ink": "#1d3f8f",
        "red": "#c62828",
        "mark": "#c8f0b4",
        "quote": "#5f6b7a",
        "sig": "#66707d",
        "grid": "#a9c8e8",
        "margin": "#e57373",
    },
    "sepia": {
        "bg": "#f0dfb8",
        "ink": "#4a2a10",
        "red": "#8b1a1a",
        "mark": "#7fc96e",
        "quote": "#7a6240",
        "sig": "#7a6240",
        "grid": "#c9ad78",
        "margin": "#e57373",
    },
}


def set_layout(name: Any) -> Any:
    """Switch the page size; config "page_layout" picks it."""
    global W, H, LEFT, RIGHT, TOP, BOTTOM, LAYOUT
    W, H, LEFT, RIGHT, TOP, BOTTOM = LAYOUTS[name]
    LAYOUT = name


TEXT, MATH, HEAD1, HEAD2 = (
    17,
    16,
    23,
    20,
)  # pt; kept at 17 by the owner on 2026-11-10 (prototypes 15-21)
DPI = 150
GRAIN = CELL / 2  # line heights are whole multiples of this (mm)
MIN_LINE = 1.5 * CELL  # height of one ordinary line of text (mm)
PAIR_DISPLAYS = True  # short consecutive display formulas share a line
PAIR_GAP = 4 * CELL  # room between formulas on a shared line (mm)
PARA_GAP = CELL / 2  # empty space after a paragraph
HEAD_GAP = CELL  # empty space before a heading
SPACE = 1.6  # mm between words and boxes on a line
MM = 25.4 / DPI  # mm per pixel

_ready = False
FALLBACKS: list[Any] = []  # formulas drawn as plain text because mathtext could not parse them


def _no_bold_face(record: Any) -> Any:
    """MV Boli and Segoe UI Symbol ship no bold face: matplotlib's warning about it says nothing new."""
    return not record.getMessage().startswith("findfont: Failed to find font weight")


def _setup() -> None:
    global _ready
    if _ready:
        return
    logging.getLogger("matplotlib.font_manager").addFilter(_no_bold_face)
    hand_file, cyr_file, maths_file = fonts()
    for f in {hand_file, cyr_file, maths_file}:
        font_manager.fontManager.addfont(str(f))
    name: Callable[[Any], str] = lambda f: font_manager.FontProperties(fname=str(f)).get_name()
    hand, cyrillic, maths = name(hand_file), name(cyr_file), name(maths_file)
    # matplotlib takes each glyph from the first family that has it: Latin from the prose font, Cyrillic
    # from the Cyrillic one, then the formula font, then symbols and DejaVu (қ ғ ҳ, ʻ)
    plt.rcParams.update(
        {
            "mathtext.fontset": "custom",
            "mathtext.rm": maths,
            "mathtext.it": maths,
            "mathtext.bf": maths,
            "mathtext.sf": maths,
            "mathtext.fallback": "stixsans",
            "font.family": list(
                dict.fromkeys([hand, cyrillic, maths, "Segoe UI Symbol", "DejaVu Sans"])
            ),
        }
    )
    _ready = True


DOT_LEADER = "․"  # "one dot leader": a full stop on the baseline, from the next font that has it


def baseline_dots(s: Any) -> Any:
    """MV Boli draws "." at half the x-height, so "= 1." and "1. Hosilani" read as a multiplication dot
    (prototype of 2026-11-10). Outside $...$ the full stop becomes U+2024, which MV Boli lacks: the
    Cyrillic font (Comic Sans MS) draws it on the baseline. Formulas keep "." (Segoe Print draws it low)."""
    if Path(FONT).name.lower() != "mvboli.ttf" or "." not in s:
        return s
    parts = re.split(r"(\$[^$]*\$)", s)
    return "".join(p if p.startswith("$") else p.replace(".", DOT_LEADER) for p in parts)


def fonts() -> Any:
    """(prose, Cyrillic, formula) font files; any one missing falls back to the bundled Patrick Hand."""
    pick: Callable[[Any], Any] = lambda f: f if Path(f).exists() else BUNDLED
    return pick(FONT), pick(CYRILLIC_FONT), pick(MATH_FONT)


# ---------- TeX that mathtext does not know ----------
DOUBLE_STRUCK = {c: chr(0x1D538 + i) for i, c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ")}
DOUBLE_STRUCK.update(
    C="ℂ", H="ℍ", N="ℕ", P="ℙ", Q="ℚ", R="ℝ", Z="ℤ"
)  # the letters Unicode placed early
REWRITE = [
    (r"\\[dt]?frac", r"\\dfrac"),
    (r"\\displaystyle|\\textstyle", ""),
    (r"\\(?:big|Big|bigg|Bigg)[lr]?", ""),
    (r"\\operatorname\{([^{}]*)\}", r"\\mathrm{\1}"),
    (r"\\text\{([^{}]*)\}", lambda m: r"\mathrm{" + m.group(1).replace(" ", r"\ ") + "}"),
    (r"\\ge(?![a-z])", r"\\geq"),
    (r"\\le(?![a-z])", r"\\leq"),
    (r"\\ne(?![a-z])", r"\\neq"),
    (r"\\dots(?![a-z])", r"\\ldots"),
    (r"\\checkmark", "✓"),
    (r"\\blacksquare", "■"),
    (r"\\tg(?![a-z])", r"\\mathrm{tg}"),
    (r"\\ctg(?![a-z])", r"\\mathrm{ctg}"),
    (r"\\arctg(?![a-z])", r"\\mathrm{arctg}"),
    (r"\\left\.|\\right\.", ""),
    (r"\\,|\\;|\\!|\\:", r"\\ "),
    (r"\\(?:no)?limits(?![a-z])", ""),
    (r"\\[lr]vert(?![a-z])", "|"),
    (r"\\[lr]Vert(?![a-z])", r"\\|"),
    (r"\\pmod\{([^{}]*)\}", r"\\ (\\mathrm{mod}\\ \1)"),
    (r"\\pmod\s*(\d+|[a-zA-Z])", r"\\ (\\mathrm{mod}\\ \1)"),
    (r"\\bmod(?![a-z])", r"\\ \\mathrm{mod}\\ "),
    (r"\\&", "&"),
    # mathtext has no \mathbb with a custom font set (oliy_matematika_tv 2746169): the Unicode letters
    (
        r"\\mathbb\s*(?:\{\s*([A-Z])\s*\}|([A-Z]))",
        lambda m: DOUBLE_STRUCK[m.group(1) or m.group(2)],
    ),
    # 2026-11-17 (Milliy_Sertifikat_BMBA 1018468: `\iff` and `\lt` made a correct proof a draft; 4 more such drafts
    # since 2026-11-08): logic, comparison and arrow macros that mathtext cannot parse
    (r"\\iff(?![a-zA-Z])", r"\\Longleftrightarrow"),
    (r"\\impliedby(?![a-zA-Z])", r"\\Longleftarrow"),
    (r"\\implies(?![a-zA-Z])", r"\\Longrightarrow"),
    (r"\\lt(?![a-zA-Z])", "<"),
    (r"\\gt(?![a-zA-Z])", ">"),
    (r"\\land(?![a-zA-Z])", r"\\wedge"),
    (r"\\lor(?![a-zA-Z])", r"\\vee"),
    (r"\\lnot(?![a-zA-Z])", r"\\neg"),
    (r"\\xrightarrow\{([^{}]*)\}", r"\\overset{\1}{\\longrightarrow}"),
    # \buildrel\frown\over{KM} (an arc over letters, Milliy_Sertifikat_BMBA 2418)
    (
        r"\\buildrel\s*(\\[a-zA-Z]+|[^\s\\])\s*\\over\s*(?:\{([^{}]*)\}|(\S))",
        lambda m: (
            r"\overset{"
            + m.group(1)
            + "}{"
            + (m.group(2) if m.group(2) is not None else m.group(3))
            + "}"
        ),
    ),
    (r"\\(mathrm|mathbf|mathit|mathsf|mathcal)\s+([A-Za-z0-9])", r"\\\1{\2}"),  # A^{\mathrm T}
    (r"\\textbf\{", r"\\mathbf{"),
    (r"\\textit\{", r"\\mathit{"),
    (r"\\textrm\{", r"\\mathrm{"),
    (r"\\hspace\*?\{[^{}]*\}", r"\\ "),
]
ONE = r"(\\[a-zA-Z]+|\{[^{}]*\}|[0-9a-zA-Z])"  # one argument: a command, a group or a single character


def underline_length(group: Any) -> Any:
    """Script-sized underscores that reach across a group, which is drawn at full size."""
    return max(2, round(1.5 * len(re.sub(r"[\\{}^_]", "", group))))


def unwrap(tex: Any, command: Any, before: Any = "", after: Any = "") -> Any:
    """Replace \\command{...} around a balanced group, which a regex cannot match when the group nests."""
    head = "\\" + command + "{"
    while (start := tex.find(head)) >= 0:
        depth, i = 1, start + len(head)
        while i < len(tex) and depth:
            depth += {"{": 1, "}": -1}.get(tex[i], 0)
            i += 1
        if depth:  # an unclosed group: leave it to the plain-text fallback
            break
        group = tex[start + len(head) : i - 1]
        tex = (
            tex[:start] + (before(group) if callable(before) else before) + group + after + tex[i:]
        )
    return tex


def braces(tex: Any, command: Any, mark: Any, stack: Any) -> Any:
    """\\underbrace{x}_{n} and \\overbrace{x}^{n}, which mathtext lacks, become \\underset{n}{x} / \\overset{n}{x}."""
    head = "\\" + command + "{"
    while (start := tex.find(head)) >= 0:
        depth, i = 1, start + len(head)
        while i < len(tex) and depth:
            depth += {"{": 1, "}": -1}.get(tex[i], 0)
            i += 1
        if depth:
            break
        group, label, end = tex[start + len(head) : i - 1], "", i
        m = re.match(r"\s*" + re.escape(mark) + r"\s*", tex[i:])
        if m:
            j = i + m.end()
            if j < len(tex) and tex[j] == "{":
                d, k = 1, j + 1
                while k < len(tex) and d:
                    d += {"{": 1, "}": -1}.get(tex[k], 0)
                    k += 1
                if not d:
                    label, end = tex[j + 1 : k - 1], k
            elif j < len(tex):
                label, end = tex[j], j + 1
        tex = (
            tex[:start]
            + ("\\" + stack + "{" + label + "}{" + group + "}" if label else "{" + group + "}")
            + tex[end:]
        )
    return tex


def _argument(tex: Any, i: Any) -> Any:
    """(the argument starting at i, wrapped in braces, end index) or None: a group (nested braces
    allowed), a command such as \\pi, or a single character."""
    while i < len(tex) and tex[i] == " ":
        i += 1
    if i >= len(tex) or tex[i] in "}^_":
        return None
    if tex[i] == "{":
        depth, j = 0, i
        while j < len(tex):
            depth += {"{": 1, "}": -1}.get(tex[j], 0)
            j += 1
            if depth == 0:
                return tex[i:j], j
        return None
    if tex[i] == "\\":
        m = re.match(r"\\[a-zA-Z]+|\\.", tex[i:])
        return "{" + cast("re.Match[str]", m).group() + "}", i + cast("re.Match[str]", m).end()
    return "{" + tex[i] + "}", i + 1


def brace_args(tex: Any, command: Any, count: Any) -> Any:
    """\\dfrac1{2^{n+1}} -> \\dfrac{1}{2^{n+1}}: mathtext needs every argument in braces
    (Milliy_Sertifikat_BMBA 1014562; a regex could not see past the nested group)."""
    out, pos = [], 0
    for m in re.finditer(r"\\" + command + r"(?![a-zA-Z])", tex):
        if m.start() < pos:
            continue
        i = m.end()
        opt = re.match(r"\s*\[[^\]]*\]", tex[i:]) if command == "sqrt" else None
        head = tex[m.start() : i] + (opt.group().strip() if opt else "")
        i += opt.end() if opt else 0
        args = []
        for _ in range(count):
            got = _argument(tex, i)
            if got is None:
                break
            args.append("{" + brace_args(got[0][1:-1], command, count) + "}")  # \dfrac{\dfrac12}{3}
            i = got[1]
        if len(args) < count:
            continue
        out.append(tex[pos : m.start()] + head + "".join(args))
        pos = i
    return "".join(out) + tex[pos:]


def normalize(tex: str) -> str:
    for pat, rep in REWRITE:
        tex = re.sub(pat, cast(Any, rep), tex)
    tex = braces(tex, "underbrace", "_", "underset")
    tex = braces(tex, "overbrace", "^", "overset")
    tex = unwrap(tex, "boxed", "{", "}")  # the braces keep \sim\boxed{x} from becoming \simx
    tex = unwrap(
        tex, "underline", lambda group: r"\underset{" + r"\_" * underline_length(group) + "}{", "}"
    )
    tex = brace_args(tex, "sqrt", 1)
    tex = brace_args(tex, "dfrac", 2)
    # spacing at either end is lost on strip() and would leave a lone "\" that escapes the closing $
    return re.sub(r"^(?:\s|\\ )+|(?:\s|\\ )+$", "", tex)


MATRIX = re.compile(
    r"\\begin\{((?:pmatrix|vmatrix|bmatrix|matrix|cases)(?:\|\d+)?)\}(.*?)\\end\{\1\}", re.S
)
ARRAY = re.compile(
    r"(?:\\left\s*([(\[|])\s*)?\\begin\{array\}(?:\{([^{}]*)\})?(.*?)\\end\{array\}"
    r"(?:\s*\\right\s*[)\]|])?",
    re.S,
)
ARRAY_KIND = {"(": "pmatrix", "[": "bmatrix", "|": "vmatrix", None: "matrix"}


def arrays_to_matrices(tex: Any) -> Any:
    """\\begin{array}{ccc|c} becomes a matrix kind that remembers its bar: "pmatrix|3" is three columns before it."""

    def convert(m: Any) -> Any:
        spec = (m.group(2) or "").strip().strip("|")
        bar = len(re.sub(r"[^a-z]", "", spec.split("|")[0])) if "|" in spec else 0
        kind = ARRAY_KIND[m.group(1)] + (f"|{bar}" if bar else "")
        return "\\begin{" + kind + "}" + m.group(3).replace("\\hline", "") + "\\end{" + kind + "}"

    return ARRAY.sub(convert, tex)


# ---------- boxes: measured pieces placed on a line ----------
def hand(style: Any = None) -> Any:
    """True for the styles whose marks are drawn by hand (DECISION-009)."""
    return (style or STYLE) == "sepia"


def paper_grid(page: Any) -> Any:
    for x in range(0, int(W) + 1, int(CELL)):
        page.ax.axvline(x, color=GRID, lw=0.45, zorder=0)
    for y in range(0, int(H) + 1, int(CELL)):
        page.ax.axhline(y, color=GRID, lw=0.45, zorder=0)
    page.ax.axvline(RIGHT + 3, color=MARGIN, lw=1.1, zorder=1)


def paper_sepia(page: Any) -> Any:
    """Aged paper: a darker vignette, a few stains and faint rules every line and a half."""
    ax = page.ax
    yy, xx = np.mgrid[0:200, 0:140]
    r = np.sqrt(((xx - 70) / 70.0) ** 2 + ((yy - 100) / 100.0) ** 2)
    rgba = np.zeros((200, 140, 4))
    rgba[..., 0], rgba[..., 1], rgba[..., 2] = 0.42, 0.26, 0.10
    rgba[..., 3] = np.clip((r - 0.45) * 0.62, 0, 0.7) ** 1.3
    ax.imshow(rgba, extent=(0, W, H, 0), zorder=0.5, aspect="auto", interpolation="bilinear")
    rnd = random.Random(8)  # the same stains on every page
    for _ in range(26):
        ax.add_patch(
            Ellipse(
                (rnd.uniform(0, W), rnd.uniform(0, H)),
                rnd.uniform(8, 38),
                rnd.uniform(8, 38),
                color="#9c6b2e",
                alpha=rnd.uniform(0.03, 0.08),
                zorder=0.4,
                lw=0,
            )
        )
    step = 1.5 * CELL
    n = int((H - TOP - step) / step) + 1
    ax.add_collection(
        LineCollection(
            [
                [(0, TOP + step - 1.0 + i * step), (W, TOP + step - 1.0 + i * step)]
                for i in range(n)
            ],
            colors=GRID,
            linewidths=0.5,
            alpha=0.5,
            zorder=0.6,
        )
    )


PAPERS = {"grid": paper_grid, "sepia": paper_sepia}


class Page:
    def __init__(self, date: Any = "") -> None:
        self.fig = plt.figure(figsize=(W / 25.4, H / 25.4), dpi=DPI)
        self.ax = self.fig.add_axes(cast(Any, [0, 0, 1, 1]))
        self.ax.set_xlim(0, W)
        self.ax.set_ylim(H, 0)
        self.ax.axis("off")
        self.bg = PALETTES[STYLE]["bg"]
        self.fig.patch.set_facecolor(self.bg)
        PAPERS[STYLE](self)
        self.index = 0
        self.marks: dict[Any, Any] = {}  # set by the Writer: page number, marks drawn per spread
        if date and SHOW_DATE:
            self.ax.text(
                RIGHT - 1,
                TOP - 2,
                baseline_dots(date),
                fontsize=16 * TEXT / 17,
                color=INK,
                ha="right",
                va="baseline",
            )
        if SIGNATURE or FOOTER_NOTE:
            self.signature(SIGNATURE)
        self.renderer = cast(Any, self.fig.canvas).get_renderer()

    def signature(self, text: Any) -> Any:
        """Grey "[Telegram icon] @menarzullayev" in the bottom right corner, below the writing area, so a page
        passed on elsewhere still names its source (owner decision of 2026-11-09)."""
        y = (BOTTOM + H) / 2 + 1.0
        line = " · ".join(
            p for p in (FOOTER_NOTE, text) if p
        )  # the AI note shares the line (DECISION-010)
        room = RIGHT - LEFT - (8.0 if text else 2.0)  # the paper plane takes its place on the left
        for size in (10, 9.5, 9, 8.5, 8, 7.5, 7):
            t = self.ax.text(
                RIGHT - 1,
                y,
                line,
                fontsize=size,
                color=SIGNATURE_INK,
                ha="right",
                va="center",
                fontfamily="DejaVu Sans",
                zorder=3,
                bbox={"boxstyle": "round,pad=0.2", "fc": self.bg, "ec": "none"},
            )
            width = t.get_window_extent(cast(Any, self.fig.canvas).get_renderer()).width * MM
            if width <= room or size == 7:
                break
            t.remove()
        if not text:
            return
        cx, r = RIGHT - 1 - width - 3.2, 2.3
        self.ax.add_patch(mpatches.Circle((cx, y), r + 0.6, color=self.bg, zorder=2))
        self.ax.add_patch(mpatches.Circle((cx, y), r, color=TELEGRAM_BLUE, zorder=3))
        # the paper plane: a white arrow-head pointing right and slightly up (y grows downwards here)
        plane = [
            (cx - 1.35, y + 0.15),
            (cx + 1.45, y - 1.05),
            (cx + 0.7, y + 1.25),
            (cx - 0.05, y + 0.55),
        ]
        self.ax.add_patch(mpatches.Polygon(plane, closed=True, color="white", zorder=4))
        fold = [(cx - 0.05, y + 0.55), (cx + 1.45, y - 1.05), (cx + 0.15, y + 1.05)]
        self.ax.add_patch(mpatches.Polygon(fold, closed=True, color="#cfe3f4", zorder=5))

    def measure(self, s: Any, size: Any) -> Any:
        t = self.ax.text(0, 0, s, fontsize=size)
        try:
            bb = t.get_window_extent(self.renderer)
        finally:
            t.remove()  # left on the page, a formula that failed here would fail again when the page is saved
        return bb.width * MM, bb.height * MM


def _rng(x: Any, y: Any) -> Any:
    """The same wobble for the same place on every run: a page rendered twice looks the same."""
    return random.Random(int(x * 97) * 7919 + int(y * 31))


def pen_line(
    ax: Any,
    pts: Any,
    colour: Any,
    lw: Any,
    rnd: Any,
    amp: Any = 0.18,
    alpha: Any = 1.0,
    z: Any = 3.2,
) -> Any:
    """A hand-drawn stroke through `pts` (mm): every point off by a fraction of a millimetre."""
    xs, ys = zip(*pts)
    ax.plot(
        [x + rnd.uniform(-amp, amp) for x in xs],
        [y + rnd.uniform(-amp, amp) for y in ys],
        color=colour,
        lw=lw,
        zorder=z,
        solid_capstyle="round",
        alpha=alpha,
    )


def pen_marker(ax: Any, x: Any, y: Any, w: Any, h: Any, colour: Any, rnd: Any) -> Any:
    """A highlighter stroke: uneven edges, rounded ends and a second thinner pass that is darker where it overlaps."""
    n = max(4, int(w / 2))
    top = [(x + w * i / n, y + rnd.uniform(-0.25, 0.25)) for i in range(n + 1)]
    bot = [(x + w * i / n, y + h + rnd.uniform(-0.25, 0.25)) for i in range(n, -1, -1)]
    pts = [(x - 0.6, y + h * 0.5), *top, (x + w + 0.7, y + h * 0.5), *bot]
    ax.add_patch(mpatches.Polygon(pts, closed=True, color=colour, alpha=0.52, zorder=2, lw=0))
    ax.add_patch(
        mpatches.Rectangle(
            (x + w * 0.05, y + h * 0.22), w * 0.9, h * 0.5, color=colour, alpha=0.16, zorder=2, lw=0
        )
    )


def pen_underline(ax: Any, x0: Any, x1: Any, y: Any, colour: Any, rnd: Any) -> Any:
    """A straight felt-pen underline in two passes (owner, 2026-12-08: the wavy line looked like a spelling error)."""
    rise = rnd.uniform(-0.15, 0.15)
    pen_line(
        ax, [(x0, y), ((x0 + x1) / 2, y + rise / 2), (x1, y + rise)], colour, 1.6, rnd, amp=0.06
    )
    pen_line(
        ax,
        [(x0 + 0.4, y + 0.12), (x1 - 0.3, y + rise + 0.1)],
        colour,
        0.9,
        rnd,
        amp=0.08,
        alpha=0.6,
    )


_deco_ids = itertools.count(1)


class Text:
    mark = False  # a key result: drawn over a green marker stroke
    deco = None  # DECISION-009: "result", "formula" or "warning", drawn by hand
    deco_id = 0  # boxes of one tag share it, so a tag counts once against the cap

    def __init__(self, page: Any, s: Any, size: Any, colour: Any = None) -> None:
        colour = INK if colour is None else colour
        s = baseline_dots(s)
        self.s, self.size, self.colour = s, size, colour
        try:
            self.w, self.h = page.measure(s, size)
        except Exception:  # a formula mathtext still cannot parse: show it plainly
            FALLBACKS.append(s)
            self.s = s.replace("$", "")
            self.w, self.h = page.measure(self.s, size)
        if "$" not in self.s:
            # plain words: one height for the font, so a word with g or y does not make its line taller
            self.h = page.measure("Ag", size)[1]

    def allowed(self, page: Any) -> Any:
        """A hand-drawn mark counts once against MARKS_PER_SPREAD; the ones over the cap are left as plain text."""
        spread = page.index // 2 if SPREAD else page.index
        seen = page.marks.setdefault(spread, set())
        if self.deco_id in seen:
            return True
        if len(seen) >= MARKS_PER_SPREAD:
            return False
        seen.add(self.deco_id)
        return True

    def decorate(self, page: Any, x: Any, cy: Any) -> Any:
        ax, rnd = page.ax, _rng(x, cy)
        if self.deco == "result":
            pen_marker(
                ax,
                x - 0.8,
                cy - 0.42 * self.h,
                self.w + 1.6 + SPACE * 0.6,
                0.84 * self.h,
                MARK,
                rnd,
            )
        elif self.deco == "formula":
            pen_underline(
                ax, x - 0.3, x + self.w + 0.3 + SPACE * 0.4, cy + 0.54 * self.h, FORMULA, rnd
            )
        elif self.deco == "warning":
            seen = page.__dict__.setdefault("_warned", set())
            if round(cy) not in seen:  # one bar and one "!" per line, however many words
                seen.add(round(cy))
                half = MIN_LINE / 2 - 0.3
                pen_line(
                    ax,
                    [(LEFT - 3.0, cy - half), (LEFT - 3.0, cy + half)],
                    WARNING,
                    2.2,
                    rnd,
                    amp=0.12,
                )
                ax.text(
                    LEFT - 7.6,
                    cy + 0.2,
                    "!",
                    fontsize=19 * TEXT / 17,
                    color=WARNING,
                    fontweight="bold",
                    ha="center",
                    va="center",
                    fontfamily="DejaVu Sans",
                    zorder=3.3,
                    rotation=rnd.uniform(-6, 6),
                )

    def draw(self, page: Any, x: Any, cy: Any, rnd: Any) -> Any:
        if hand():
            if self.deco and self.allowed(page):
                self.decorate(page, x, cy)
        elif self.mark:
            page.ax.add_patch(
                mpatches.Rectangle(
                    (x - 0.8, cy - 0.42 * self.h),
                    self.w + 1.6 + SPACE * 0.6,
                    0.84 * self.h,
                    color=MARK,
                    zorder=2,
                    lw=0,
                )
            )
        page.ax.text(
            x,
            cy,
            self.s,
            fontsize=self.size,
            color=self.colour,
            ha="left",
            va="center",
            rotation=rnd.uniform(-0.4, 0.4),
            rotation_mode="anchor",
            zorder=3,
        )


class Gap:
    """Empty room between two formulas that share a line."""

    s, h = "", 0.0

    def __init__(self, w: Any) -> None:
        self.w = w

    def draw(self, page: Any, x: Any, cy: Any, rnd: Any) -> Any:
        pass


class Matrix:
    def __init__(self, page: Any, kind: Any, body: Any, size: Any, colour: Any = None) -> None:
        colour = INK if colour is None else colour
        self.kind, _, bar = kind.partition("|")
        self.bar = int(bar or 0)
        self.size, self.colour = size, colour
        rows = [r for r in re.split(r"\\\\", body) if r.strip()]
        self.cells = [
            [
                Text(page, f"${normalize(c)}$" if c.strip() else " ", size, colour)
                for c in r.split("&")
            ]
            for r in rows
        ]
        n = max(len(r) for r in self.cells)
        self.colw = [max((r[j].w for r in self.cells if j < len(r)), default=0) for j in range(n)]
        self.rowh = max(max(c.h for c in r) for r in self.cells) + 1.6
        self.pad, self.gap = 2.2, 3.0
        self.w = sum(self.colw) + self.gap * (n - 1) + 2 * self.pad
        self.h = self.rowh * len(self.cells) + 1.0

    def draw(self, page: Any, x: Any, cy: Any, rnd: Any) -> Any:
        top, bot = cy - self.h / 2, cy + self.h / 2
        ax, kw = page.ax, {"color": self.colour, "lw": 1.0, "zorder": 3}
        if self.kind == "vmatrix":
            ax.plot([x + 0.4, x + 0.4], [top, bot], **kw)
            ax.plot([x + self.w - 0.4, x + self.w - 0.4], [top, bot], **kw)
        elif self.kind in ("pmatrix", "bmatrix"):
            ys = [top + (bot - top) * i / 20 for i in range(21)]
            bow: Callable[[float], float] = lambda y: (
                1.4 * (1 - ((2 * (y - top) / (bot - top)) - 1) ** 2)
            )
            if self.kind == "pmatrix":
                ax.plot([x + 1.6 - bow(y) for y in ys], ys, **kw)
                ax.plot([x + self.w - 1.6 + bow(y) for y in ys], ys, **kw)
            else:
                for edge, d in ((x + 0.4, 1.2), (x + self.w - 0.4, -1.2)):
                    ax.plot([edge + d, edge, edge, edge + d], [top, top, bot, bot], **kw)
        elif self.kind == "cases":
            ax.text(
                x,
                cy,
                "{",
                fontsize=self.size * len(self.cells) * 0.9,
                color=self.colour,
                va="center",
            )
        if 0 < self.bar < len(self.colw):
            at = x + self.pad + sum(self.colw[: self.bar]) + self.gap * (self.bar - 0.5)
            ax.plot([at, at], [top, bot], **kw)
        for i, row in enumerate(self.cells):
            yy = top + 0.5 + self.rowh * (i + 0.5)
            xx = x + self.pad
            for j, c in enumerate(row):
                off = (self.colw[j] - c.w) / 2 if self.kind != "cases" else 0
                c.draw(page, xx + off, yy, rnd)
                xx += self.colw[j] + self.gap


def math_boxes(page: Any, tex: Any, size: Any, colour: Any = None) -> Any:
    """A formula as boxes: matrices drawn by hand, everything between them by mathtext."""
    colour = INK if colour is None else colour
    out, pos = [], 0
    tex = arrays_to_matrices(tex)
    for m in MATRIX.finditer(tex):
        seg = normalize(tex[pos : m.start()])
        if seg:
            out.append(Text(page, f"${seg}$", size, colour))
        out.append(cast(Any, Matrix(page, m.group(1), m.group(2), size, colour)))
        pos = m.end()
    seg = normalize(tex[pos:])
    if seg:
        out.append(Text(page, f"${seg}$", size, colour))
    return out


INLINE = re.compile(r"(?<!\$)\$(?!\$)([^$\n]+?)\$(?!\$)")


MARKED = re.compile(r"==(.+?)==")
# DECISION-009 tags. "++formula++" and "!!warning!!" are stricter than "==": an opening tag must follow a space (or the
# start) and be followed by a non-space, and a closing one must follow a non-space, so "i++ and j++" in an
# informatics answer and "Ajoyib!!" are left alone.
TAGS = re.compile(
    r"==(?P<result>.+?)==|(?<![\w+])\+\+(?=\S)(?P<formula>.+?)(?<=\S)\+\+(?![\w+])"
    r"|(?<![\w!])!!(?=\S)(?P<warning>.+?)(?<=\S)!!(?![\w!])"
)


def strip_tags(text: Any) -> Any:
    """The reply text without the notebook tags: for a message, where "==" and "++" would show as they are."""
    return TAGS.sub(lambda m: m.group("result") or m.group("formula") or m.group("warning"), text)


def inline_boxes(page: Any, text: Any, size: Any, colour: Any = None) -> Any:
    """Words and inline formulas of a paragraph, each a box to be wrapped. ==result== is drawn over a green
    marker, ++formula++ underlined, !!warning!! in blue with a bar in the margin (hand-drawn styles)."""
    colour = INK if colour is None else colour
    if TAGS.search(text):
        out, pos = [], 0
        for m in TAGS.finditer(text):
            out += inline_boxes(page, text[pos : m.start()], size, colour)
            kind = m.lastgroup
            tag_id = next(_deco_ids)
            ink = WARNING if kind == "warning" and hand() else colour
            for b in inline_boxes(page, m.group(cast(Any, kind)), size, ink):
                if hasattr(b, "deco"):
                    b.deco, b.deco_id = kind, tag_id
                    b.mark = kind == "result"
                out.append(b)
            pos = m.end()
        return out + inline_boxes(page, text[pos:], size, colour)
    out = []
    pos = 0
    text = re.sub(r"\*\*|__|`", "", text)
    for m in INLINE.finditer(text):
        out += [Text(page, w, size, colour) for w in text[pos : m.start()].split()]
        out += math_boxes(page, m.group(1), size * INLINE_MATH_SCALE, colour)
        pos = m.end()
    out += [Text(page, w, size, colour) for w in text[pos:].split()]
    return out


# ---------- the document ----------
def blocks(markdown: Any) -> Any:
    """(kind, payload) blocks from the reply's Markdown."""
    text = re.sub(r"</?details>|\{\{figure(?:\s+\d)?\}\}", "", markdown)
    text = re.sub(r"<summary>(.*?)</summary>", r"### \1", text)
    out: list[tuple[str, Any]] = []
    for raw in re.split(r"\n\s*\n", text):
        b = raw.strip()
        if not b:
            continue
        if b.startswith("<table"):
            rows = [
                [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<t[hd]>(.*?)</t[hd]>", r)]
                for r in re.findall(r"<tr>(.*?)</tr>", b)
            ]
            out.append(("table", rows))
            continue
        img = re.fullmatch(r"!\[([^\]]*)\]\(tg://photo\?id=[fp](\d+)\)", b)
        if img:
            out.append(("image", int(img.group(2))))
            continue
        for line in b.splitlines() if not b.startswith("$$") else [b]:
            line = line.rstrip()
            if not line or re.fullmatch(
                r"\s*(?:-{3,}|\*{3,}|_{3,})\s*", line
            ):  # empty, or a --- rule
                continue
            h = re.match(r"(#{1,3})\s+(.*)", line)
            d = re.fullmatch(r"\$\$(.+?)\$\$", line.strip(), re.S)
            if h:
                out.append(("head%d" % len(h.group(1)), h.group(2).strip()))
            elif line.lstrip().startswith(">"):
                out.append(("quote", line.lstrip()[1:].strip()))
            elif d and MARKED.search(d.group(1)):
                # "$$4x=20\Rightarrow ==x=5==$$": mathtext drew the marker as "= =" (icc_kimyo_guruh 2650751);
                # drawn inline instead, the marked part over the green marker
                parts = enumerate(MARKED.split(d.group(1)))
                inline = [
                    f"==${p}$==" if i % 2 else f"${p.strip()}$" for i, p in parts if p.strip()
                ]
                out.append(("para", " ".join(inline)))
            elif d:
                out.append(("display", d.group(1)))
            else:
                line = re.sub(r"^\s*[-*]\s+", "• ", line)
                # a display formula sharing its line with text ("$$\omega=80\%$$ ✅") is drawn inline: as
                # "$$...$$" mathtext reads it as text and the page fell back to raw LaTeX (Kimyo_Sertifikat_Chat 784748)
                line = re.sub(r"\$\$(.+?)\$\$", r"$\1$", line)
                out.append(("para", line))
    return out


class Writer:
    def __init__(
        self,
        out_stem: Any,
        date: Any = "",
        figures: Any = None,
        seed: Any = 1,
        answer_on_new_page: Any = False,
        dry: Any = False,
    ) -> None:
        _setup()
        self.out_stem, self.date, self.figures = Path(out_stem), date, figures or {}
        self.rnd = random.Random(seed)
        self.pages: list[Any] = []
        self.page: Any = None
        self.y = 0.0
        self.finished: list[Any] = []
        self.title = ""
        self.answer_top: float | None = None
        self.answer_split = False  # the boxed answer ran over a page break
        self.answer_on_new_page = answer_on_new_page
        self.dry = dry  # lay the pages out only, to count them: nothing is saved
        self.marks: dict[Any, Any] = {}  # hand-drawn marks per spread, shared by the pages
        self.new_page()

    def new_page(self) -> Any:
        in_answer = self.answer_top is not None
        if self.page:
            self.finish_page()
        self.page = Page(self.date if not self.finished else "")
        self.page.index, self.page.marks = len(self.finished), self.marks
        self.y = TOP + CELL
        if in_answer:  # the box goes on around the rest of the answer
            self.answer_split = True
            self.answer_top = self.y
            self.last_right = 0.0

    def finish_page(self) -> Any:
        self.close_answer()
        self.finished.append(self.page)  # saved at the end, when the number of pages is known

    def save_all(self) -> Any:
        """Number the pages of a longer answer ("2/3", with the problem's title from page 2 on) and save."""
        total = len(self.finished)
        if self.dry:
            for page in self.finished:
                plt.close(page.fig)
            self.pages = [None] * total
            return
        for n, page in enumerate(self.finished, 1):
            if PAGE_NUMBERS and total > 1:
                page.ax.text(
                    RIGHT - 1,
                    TOP - 2 + (5 if n == 1 and self.date and SHOW_DATE else 0),
                    f"{n}/{total}",
                    fontsize=13,
                    color=SIGNATURE_INK,
                    ha="right",
                    va="baseline",
                    fontfamily="DejaVu Sans",
                )
                if n > 1 and self.title:
                    title = self.title if len(self.title) <= 60 else self.title[:59] + "…"
                    page.ax.text(
                        LEFT,
                        TOP - 2,
                        title,
                        fontsize=11,
                        color=SIGNATURE_INK,
                        ha="left",
                        va="baseline",
                        fontfamily="DejaVu Sans",
                    )
            path = self.out_stem.with_name(f"{self.out_stem.name}_{n}.png")
            page.fig.savefig(path, dpi=DPI, facecolor=page.fig.get_facecolor())
            plt.close(page.fig)
            self.pages.append(path)

    def room(self, h: Any) -> Any:
        if self.y + h > BOTTOM:
            self.new_page()

    def line(self, boxes: Any, indent: Any = 0.0) -> Any:
        """Place boxes on as many lines as needed; line heights are whole multiples of GRAIN."""
        if not boxes:
            return
        space = SPACE
        width = RIGHT - LEFT - indent
        rows: list[list[Any]] = []
        cur: list[Any] = []
        w = 0.0
        for b in boxes:
            stuck = (
                getattr(b, "s", "") in PUNCTUATION
            )  # a lone : or . stays with the word before it
            if cur and not stuck and w + space + b.w > width:
                rows.append(cur)
                cur, w = [], 0.0
            cur.append(b)
            w += (space if len(cur) > 1 and not stuck else 0) + b.w
        rows.append(cur)
        for r in rows:
            h = max(b.h for b in r)
            lh = max(MIN_LINE, math.ceil((h + 2.0) / GRAIN) * GRAIN)
            self.room(lh)
            cy = self.y + lh / 2 + (0.8 if lh == MIN_LINE else 0)
            x = LEFT + indent + self.rnd.uniform(-0.5, 0.5)
            for k, b in enumerate(r):
                if k and getattr(b, "s", "") in PUNCTUATION:
                    x -= space
                b.draw(self.page, x, cy, self.rnd)
                x += b.w + space
            self.y += lh
            self.last_right = max(getattr(self, "last_right", 0), x)
            self.last_bottom = cy + h / 2  # where the ink of this line ends

    def quote(self, text: Any, tight: Any = False) -> Any:
        """A grey note with a bar on its left, like a Telegram quote. `tight`: the closing note and the
        compacted statement of the hand-drawn styles use closer lines."""
        global MIN_LINE
        self.y += PARA_GAP
        page, top = self.page, self.y
        old = MIN_LINE
        if tight:
            MIN_LINE = 1.15 * CELL
        try:
            self.line(inline_boxes(self.page, text, QUOTE, QUOTE_INK), indent=CELL)
        finally:
            MIN_LINE = old
        if self.page is page:  # the bar is skipped when the note ran onto a new page
            self.page.ax.plot(
                [LEFT + CELL / 3] * 2, [top + 1.0, self.y - 1.0], color=QUOTE_INK, lw=1.6
            )

    def close_answer(self) -> Any:
        if self.answer_top is not None and self.page:
            right = min(RIGHT, getattr(self, "last_right", RIGHT))
            if hand():
                self.answer_frame(self.page, LEFT - 2, self.answer_top, right + 1.0, self.y)
            else:
                self.page.ax.add_patch(
                    mpatches.Rectangle(
                        (LEFT - 2, self.answer_top),
                        right - LEFT + 3,
                        self.y - self.answer_top,
                        fill=False,
                        ec=RED,
                        lw=1.2,
                        zorder=3,
                    )
                )
        self.answer_top = None

    def answer_frame(self, page: Any, x0: Any, y0: Any, x1: Any, y1: Any) -> Any:
        """The answer in a hand-drawn red frame, corners overshooting, with a red star in the margin."""
        ax, rnd = page.ax, _rng(x0, y0)
        j: Callable[[], float] = lambda: rnd.uniform(-0.2, 0.2)
        sides = [
            [(x0 - 0.9, y0 + j()), (x1 + 0.7, y0 + j())],
            [(x1 + j(), y0 - 0.6), (x1 + j(), y1 + 0.8)],
            [(x1 + 0.5, y1 + j()), (x0 - 0.7, y1 + j())],
            [(x0 + j(), y1 + 0.6), (x0 + j(), y0 - 0.8)],
        ]
        for a, b in sides:
            pts = [a, ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), b]
            pen_line(ax, pts, RED, 1.5, rnd, amp=0.16)
            pen_line(ax, pts, RED, 0.8, rnd, amp=0.22, alpha=0.7)
        ax.text(
            LEFT - 7.4,
            y0 + 2.6,
            "★",
            fontsize=17 * TEXT / 17,
            color=RED,
            ha="center",
            va="center",
            fontfamily="DejaVu Sans",
            zorder=3.3,
            rotation=rnd.uniform(-8, 8),
        )

    def fitted(self, tex: Any, colour: Any) -> Any:
        """The formula's boxes at the largest size (MATH or less) that fits one line, and their width."""
        size = MATH
        while True:
            boxes = math_boxes(self.page, tex, size, colour)
            total = sum(b.w for b in boxes) + SPACE * (len(boxes) - 1)
            if total <= RIGHT - LEFT - CELL or size <= 10:
                return boxes, total
            size -= 1

    def display(self, tex: Any, colour: Any) -> Any:
        self.displays([tex], colour)

    def displays(self, texs: Any, colour: Any) -> Any:
        """Consecutive display formulas; short ones share a line, side by side, as in a notebook."""
        width = RIGHT - LEFT - CELL
        row: list[Any] = []
        used = 0.0
        for tex in texs:
            boxes, w = self.fitted(tex, colour)
            # "=…", "+…": the previous formula goes on; it follows it closely or starts the next line
            more = tex.lstrip()[:1] in ("=", "+", "-") or tex.lstrip().startswith(
                ("\\cdot", "\\Rightarrow")
            )
            gap = SPACE if more else PAIR_GAP
            if row and (not PAIR_DISPLAYS or used + gap + w > width):
                self.line(row, indent=CELL)
                row, used = [], 0.0
            if row:
                if not more:
                    row.append(Gap(PAIR_GAP - 2 * SPACE))
                used += gap
            row += boxes
            used += w
        self.line(row, indent=CELL)

    def table(self, rows: Any, colour: Any) -> Any:
        cell: Callable[[str], str] = lambda c: INLINE.sub(
            lambda m: "$" + normalize(m.group(1)) + "$", c
        )
        cells = [[Text(self.page, cell(c), TEXT - 1, colour) for c in r] for r in rows]
        n = max(len(r) for r in cells)
        colw = [max(r[j].w for r in cells if j < len(r)) + 4 for j in range(n)]
        rowh = max(2, math.ceil((max(c.h for r in cells for c in r) + 2) / CELL)) * CELL
        self.room(rowh * len(cells) + CELL)
        x0, y0 = LEFT + CELL, self.y + CELL / 2
        ax = self.page.ax
        for i, r in enumerate(cells):
            x = x0
            for j, c in enumerate(r):
                c.draw(self.page, x + 2, y0 + rowh * (i + 0.5), self.rnd)
                x += colw[j]
        total = sum(colw)
        for i in range(len(cells) + 1):
            ax.plot([x0, x0 + total], [y0 + rowh * i] * 2, color=colour, lw=0.9, zorder=3)
        x = x0
        for j in range(n + 1):
            ax.plot([x, x], [y0, y0 + rowh * len(cells)], color=colour, lw=0.9, zorder=3)
            x += colw[j] if j < n else 0
        self.y = y0 + rowh * len(cells) + CELL / 2
        # the answer frame must hold the table (TVfizika_group 218529, 2026-12-08: its edge cut the I column)
        self.last_right = max(getattr(self, "last_right", 0.0), x0 + total)

    def image(self, n: Any) -> Any:
        path = self.figures.get(n)
        if not path or not Path(path).exists():
            return
        try:
            img = plt.imread(str(path))
        except Exception:  # a broken drawing is left out, the pages still get written
            FALLBACKS.append(f"image {path}")
            return
        h_px, w_px = img.shape[:2]
        w = min(RIGHT - LEFT - 2 * CELL, 140.0)
        h = w * h_px / w_px
        tallest = min(120.0, 0.45 * (BOTTOM - TOP))  # a fixed 120 mm pushed it off a small page
        if h > tallest:
            h, w = tallest, tallest * w_px / h_px
        left = BOTTOM - self.y - CELL
        if h > left >= 0.6 * h:
            # nearly fits: shrink it onto this page rather than leave most of the page empty
            h, w = left, left * w_px / h_px
        self.room(h + CELL)
        x0 = LEFT + CELL
        self.page.ax.imshow(img, extent=(x0, x0 + w, self.y + h, self.y), zorder=2)
        self.y += math.ceil((h + 2) / CELL) * CELL
        self.last_right = max(getattr(self, "last_right", 0.0), x0 + w)

    def write(self, markdown: Any) -> Any:
        self.title = next((p for k, p in blocks(markdown) if k == "head1"), "")
        self.title = re.sub(
            r"\$[^$]*\$|\*\*", "", strip_tags(self.title)
        ).strip()  # the page header has no formula
        answer = False
        merged: list[Any] = []  # consecutive display formulas travel together
        for kind, payload in blocks(markdown):
            if kind == "display" and merged and merged[-1][0] == "displays":
                merged[-1][1].append(payload)
            else:
                merged.append(("displays", [payload]) if kind == "display" else (kind, payload))
        for kind, payload in merged:
            if kind.startswith("head"):
                self.close_answer()
                answer = payload.lower().startswith("javob")
                size = {"head1": HEAD1, "head2": HEAD2}.get(kind, TEXT + 1)
                if self.y > TOP + 2 * CELL:
                    self.y += HEAD_GAP if kind != "head3" else 0
                if answer and self.answer_on_new_page and self.y > TOP + 2 * CELL:
                    self.new_page()  # the second pass: the answer starts a page of its own
                boxes = inline_boxes(self.page, payload, size)
                # a heading keeps its first lines with it: 3 cells left "4. Umumiy qarshilik va tok" alone at the
                # foot of a page (TVfizika_group 218529, 2026-12-08)
                self.room((3 if kind == "head3" else 9) * CELL)
                self.line(boxes)
                if kind != "head3":
                    right = LEFT + sum(b.w for b in boxes) + SPACE * (len(boxes) - 1)
                    under = min(self.last_bottom + 0.4, self.y - 0.4)  # just under the letters
                    self.page.ax.plot(
                        [LEFT, min(right, RIGHT)], [under, under - 0.2], color=INK, lw=0.9
                    )
                if answer:
                    self.answer_top = self.y
                    self.last_right = 0.0  # the box fits the answer, not the widest line so far
                continue
            if kind == "quote":
                self.close_answer()  # the note is not part of the boxed answer
                answer = False
                self.quote(payload, tight=hand())
                continue
            colour = RED if answer else INK
            if kind == "displays":
                self.displays(payload, colour)
            elif kind == "para":
                self.line(inline_boxes(self.page, payload, TEXT, colour))
                if not payload.startswith("• "):
                    self.y += PARA_GAP  # empty space after a paragraph, not inside a list
            elif kind == "table":
                self.table(payload, colour)
            elif kind == "image":
                self.image(payload)
        self.finish_page()
        self.save_all()
        return self.pages


def combine(pages: Any, per_image: Any = 4, columns: Any = 2) -> Any:
    """Pages tiled into fewer pictures, `per_image` to a picture in a grid of `columns` (owner decision of
    2026-11-09: a guard bot deleted two pages of a six-page album as writing too fast). A grid and not a
    tall strip: Telegram shrinks a photo to 2560 px on its longer side, which would make a strip of pages
    unreadable, while a 2x2 grid keeps each page about 900 px wide."""
    from PIL import Image

    pages = [Path(p) for p in pages]
    if len(pages) <= 2:
        return pages
    out = []
    for k in range(0, len(pages), per_image):
        group = [Image.open(p).convert("RGB") for p in pages[k : k + per_image]]
        w, h = group[0].size
        cols = min(columns, len(group))
        rows = math.ceil(len(group) / cols)
        gap = 12
        sheet = Image.new(
            "RGB", (cols * w + (cols - 1) * gap, rows * h + (rows - 1) * gap), "#d9dde3"
        )
        for i, im in enumerate(group):
            sheet.paste(im.resize((w, h)), ((i % cols) * (w + gap), (i // cols) * (h + gap)))
        path = pages[k].with_name(f"{pages[k].stem}_set{k // per_image + 1}.png")
        sheet.save(path)
        out.append(path)
    return out


# ---------- DECISION-009: prepared text, paper context, open notebook ----------
STATEMENT = re.compile(r"\*\*(?:Shart|Условие|Шарт)")
STEP_START = re.compile(
    r"\n(?=(?:#{2,3} |\*\*(?:Berilgan|Topish|Yechish|Reja|Belgilash|Hisob|Qadam|\d)|\d+[.)]\s))"
)
LEAD = re.compile(r"^((?:Demak|Демак|Значит|Итак|Следовательно),\s+)(.+?)(\.(?=\s|$)|$)")


def quote_statement(markdown: Any) -> Any:
    """The statement (prose lines after **Shart.**) as a grey quote, which the hand-drawn styles set smaller and
    closer: it is a copy of the task, not the work. Display formulas, tables and images stay as they are."""
    m = STATEMENT.search(markdown)
    if not m:
        return markdown
    after = markdown[m.start() :]
    cut = STEP_START.search(after, 5)
    stmt, rest = (after[: cut.start()], after[cut.start() :]) if cut else (after, "")
    # the statement is its paragraph plus the display formulas, option lines and lists that follow it; the first
    # prose paragraph after that is the solution (a reply whose steps carry no "1." marker had its whole first solution
    # set as a grey quote: oliy_matematika_tv 2746453, 2026-11-20)
    blocks_ = stmt.split("\n\n")
    keep = 1
    while keep < len(blocks_) and re.match(
        r"\s*(?:\$\$|<|!\[|>|[•*-]\s|[A-Da-d1-9][.)]\s)", blocks_[keep]
    ):
        keep += 1
    stmt, rest = (
        "\n\n".join(blocks_[:keep]),
        "\n\n".join(blocks_[keep:]) + rest if keep < len(blocks_) else rest,
    )
    if keep < len(blocks_):
        rest = "\n\n" + rest
    lines = []
    for ln in stmt.split("\n"):
        if not ln.strip() or ln.lstrip().startswith(("<", "$$", ">", "![")):
            lines.append(ln)
        else:
            lines.append("> " + re.sub(r"^\s*[-*]\s+", "• ", ln))
    # every problem's statement, not only the first one (fizika_masalayechim 108057, 2026-12-08: 52 grey, 53-55 plain)
    return markdown[: m.start()] + "\n".join(lines) + quote_statement(rest)


def ensure_marks(markdown: Any, limit: Any = 6) -> Any:
    """A model that tagged no result gets the obvious ones: the first sentence of a "Demak, ..." line that has a
    number or formula in it (DECISION-009). Nothing is added when the model marked any result itself."""
    if "==" in markdown:
        return markdown
    out, added = [], 0
    for ln in markdown.split("\n"):
        m = LEAD.match(ln) if added < limit and not ln.startswith((">", "|", "<", "$$")) else None
        if m and re.search(r"\d|\$", m.group(2)) and "++" not in ln and "!!" not in ln:
            ln = f"{m.group(1)}=={m.group(2)}=={m.group(3)}{ln[m.end() :]}"
            added += 1
        out.append(ln)
    return "\n".join(out)


WARNING_QUOTE = re.compile(r"^>\s*⚠️?\s*(.+)$", re.M)
ASSUMPTION = re.compile(r"^\*\*Taxmin\.\*\*\s*(.+)$", re.M)


INVITATION = re.compile(
    r"(?:Xato topsangiz|Shart boshqacha|Хато топсангиз|"
    r"Шарт бошқача|Если найдёте|"
    r"Если условие другое)"
)


def warning_head(text: Any) -> Any:
    """A gate warning without its closing invitation ("Xato topsangiz, javob ostida yozing"): what the gate found and,
    for a reading warning, how the photo was read; the footer already invites the reader to write."""
    keep = []
    for sentence in re.split(r"\.\s+(?=[A-ZА-ЯЎҚҒҲ])", text.strip()):
        if INVITATION.match(sentence):
            break
        keep.append(sentence.rstrip("."))
    return ". ".join(keep) or text.strip()


def banner_up(markdown: Any) -> Any:
    """The reading assumption ("**Taxmin.** ...") and the gate warnings ("> ⚠️ ...") move to the top of the
    first page as one blue warning paragraph, above the title (DECISION-010): the reader meets them before the
    solution, not after it. Without any, the text is unchanged."""
    found = [m.group(1).strip() for m in ASSUMPTION.finditer(markdown)]
    # a gate warning keeps only its first sentence (with what the gate could not confirm): the rest of it, "Xato
    # topsangiz, javob ostida yozing", is the footer's job
    found += [warning_head(m.group(1)) for m in WARNING_QUOTE.finditer(markdown)]
    if not found:
        return markdown
    body = ASSUMPTION.sub("", WARNING_QUOTE.sub("", markdown))
    body = re.sub(r"\n{3,}", "\n\n", body).lstrip()
    text = " ".join(t.replace("!!", "!") for t in found)
    label = "Taxmin: " if ASSUMPTION.search(markdown) else ""
    return f"!!{label}{text}!!" + chr(10) * 2 + body


def prepare(markdown: Any) -> Any:
    """The text as the hand-drawn styles draw it."""
    return ensure_marks(quote_statement(banner_up(markdown)))


@contextlib.contextmanager
def footer_for(markdown: Any) -> Any:
    """The closing AI-note quote of a hand-drawn page moves into its footer line (DECISION-010): the text without
    the quote is yielded and FOOTER_NOTE is set while the pages are drawn. Plain styles keep the quote."""
    global FOOTER_NOTE
    if not hand():
        yield markdown
        return
    from tgsolver.modules.telegram.domain.disclosure import FOOTER_NOTES, split_note

    body, lang = split_note(markdown)
    old = FOOTER_NOTE
    FOOTER_NOTE = FOOTER_NOTES[lang] if body != markdown else ""
    try:
        yield body
    finally:
        FOOTER_NOTE = old


@contextlib.contextmanager
def paper(style: Any, scale: Any = 1.0, tall: Any = 1.0) -> Any:
    """Palette (and, for scale/tall other than 1, font size and page height) of one render. Module state is shared,
    so the caller holds the render lock; everything is put back afterwards."""
    names = (
        "STYLE",
        "INK",
        "RED",
        "MARK",
        "QUOTE_INK",
        "SIGNATURE_INK",
        "GRID",
        "MARGIN",
        "H",
        "BOTTOM",
        "CELL",
        "TEXT",
        "MATH",
        "HEAD1",
        "HEAD2",
        "QUOTE",
        "MIN_LINE",
        "GRAIN",
        "PAIR_GAP",
        "PARA_GAP",
        "HEAD_GAP",
    )
    g = globals()
    saved = {n: g[n] for n in names}
    try:
        pal = PALETTES[style]
        g.update(
            STYLE=style,
            INK=pal["ink"],
            RED=pal["red"],
            MARK=pal["mark"],
            QUOTE_INK=pal["quote"],
            SIGNATURE_INK=pal["sig"],
            GRID=pal["grid"],
            MARGIN=pal["margin"],
        )
        g["H"] = saved["H"] * tall
        g["BOTTOM"] = saved["BOTTOM"] + g["H"] - saved["H"]
        g["CELL"] = saved["CELL"] * scale
        for n in ("TEXT", "MATH", "HEAD1", "HEAD2", "QUOTE"):
            g[n] = saved[n] * scale
        g.update(
            MIN_LINE=1.5 * g["CELL"],
            GRAIN=g["CELL"] / 2,
            PAIR_GAP=4 * g["CELL"],
            PARA_GAP=g["CELL"] / 2,
            HEAD_GAP=g["CELL"],
        )
        yield
    finally:
        g.update(saved)


def spread_image(paths: Any, out: Any) -> Any:
    """Pages side by side in one picture, a shadow along the fold: an open notebook."""
    from PIL import Image, ImageColor, ImageDraw

    ims = [Image.open(p).convert("RGB") for p in paths]
    w, h = ims[0].size
    bg = ImageColor.getrgb(PALETTES[STYLE]["bg"])
    sheet = Image.new("RGB", (w * len(ims), h), bg)
    for k, im in enumerate(ims):
        sheet.paste(im, (k * w, 0))
    if len(ims) == 2:
        d = ImageDraw.Draw(sheet)
        for x in range(w - 16, w + 16):
            a = 1 - abs(x - w) / 16
            d.line([(x, 0), (x, h)], fill=tuple(int(c - 90 * a) for c in bg))
    sheet.save(out)
    return Path(out)


def render_spread(
    markdown: Any, out_stem: Any, date: Any = "", figures: Any = None, seed: Any = 1
) -> Any:
    """An open notebook: the answer on two pages side by side in one picture, at the largest font scale of
    SPREAD_SCALES that fits. Longer than that at the smallest scale: several spreads at SPREAD_FALLBACK."""
    with footer_for(markdown) as body:
        return _render_spread(prepare(body) if hand() else body, out_stem, date, figures, seed)


def _render_spread(markdown: Any, out_stem: Any, date: Any, figures: Any, seed: Any) -> Any:
    mark = len(FALLBACKS)
    chosen = SPREAD_FALLBACK
    for s in SPREAD_SCALES:
        with paper(STYLE, s, SPREAD_TALL):
            count = len(_render_pages(markdown, out_stem, date, figures, seed, dry=True))
        del FALLBACKS[mark:]  # the real render below reports the same formulas once
        if count <= 2:
            chosen = s
            break
    with paper(STYLE, chosen, SPREAD_TALL):
        pages = _render_pages(markdown, out_stem, date, figures, seed, two_pass=False)
        if len(pages) == 1:
            return pages
        stem = Path(out_stem)
        out = [
            spread_image(pages[k : k + 2], stem.with_name(f"{stem.name}_spread{k // 2 + 1}.png"))
            for k in range(0, len(pages), 2)
        ]
    for p in pages:
        Path(p).unlink(missing_ok=True)
    return out


def render(markdown: Any, out_stem: Any, date: Any = "", figures: Any = None, seed: Any = 1) -> Any:
    """Write the reply as notebook pages; return the PNG paths, one per page (one per open notebook with SPREAD)."""
    if SPREAD:
        return render_spread(markdown, out_stem, date, figures, seed)
    if hand():
        with paper(STYLE), footer_for(markdown) as body:
            return _render_pages(prepare(body), out_stem, date, figures, seed)
    return _render_pages(markdown, out_stem, date, figures, seed)


def _render_pages(
    markdown: Any,
    out_stem: Any,
    date: Any = "",
    figures: Any = None,
    seed: Any = 1,
    dry: Any = False,
    two_pass: Any = True,
) -> Any:
    """The pages of the reply as PNG paths (or only counted, with `dry`).

    The boxed answer is kept on one page: when it ran over a page break ("b) 840 kJ" alone on the last
    page, icc_kimyo_guruh 2649826, 2026-11-12), the pages are written again with the answer starting a new
    page. An answer longer than a page still breaks, with the box drawn on every page it covers."""
    mark = len(FALLBACKS)
    first = Writer(out_stem, date, figures, seed, dry=dry)
    pages = first.write(markdown)
    if dry or not two_pass or not first.answer_split:
        return pages
    del FALLBACKS[mark:]  # the second pass reports the same formulas again
    second = Writer(out_stem, date, figures, seed, answer_on_new_page=True)
    again = second.write(markdown)
    for p in set(pages) - set(again):  # a page the first pass needed and the second does not
        Path(p).unlink(missing_ok=True)
    return again
