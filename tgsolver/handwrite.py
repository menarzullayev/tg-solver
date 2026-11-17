"""A reply as pages of a squared school notebook, in a handwriting font.

Input is the same Markdown + LaTeX a rich reply uses (headings, paragraphs with $inline$
maths, $$display$$ blocks, <details>, <table bordered compact>, lists, ![figure](tg://photo)).
Matplotlib's mathtext draws the formulas; it has no matrices, so pmatrix/vmatrix are laid
out here cell by cell, and the TeX it does not know is rewritten first (normalize).
"""
import math
import random
import re
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

# Prose: MV Boli (owner's choice of 2026-11-10 from the prototype page, over Patrick Hand of 2026-11-04).
# MV Boli has no Cyrillic, so Cyrillic letters come from Comic Sans MS (chosen the same day); Comic Sans
# lacks қ ғ ҳ, which fall through to DejaVu Sans as before. Formulas stay in Segoe Print (2026-11-05):
# a handwriting t reads as + in a formula. All three are Windows fonts, not bundled: without them the
# bundled Patrick Hand (SIL OFL, assets/fonts) is used, as it was until 2026-11-10.
BUNDLED = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "PatrickHand-Regular.ttf"
WINDOWS_FONTS = Path(r"C:\Windows\Fonts")
FONT = WINDOWS_FONTS / "mvboli.ttf"
CYRILLIC_FONT = WINDOWS_FONTS / "comic.ttf"
MATH_FONT = WINDOWS_FONTS / "segoepr.ttf"
PUNCTUATION = {".", ",", ":", ";", ")", "!", "?", "․"}   # ․: the baseline dot MV Boli's "." becomes
INLINE_MATH_SCALE = 0.88    # Segoe Print runs wider than the prose font at the same size (kept for MV Boli, 2026-11-10)
INK, RED, GRID, MARGIN = "#1d3f8f", "#c62828", "#a9c8e8", "#e57373"
SIGNATURE = "@menarzullayev"          # config "page_signature" overrides it; "" draws none
# signature and page numbers: #8a94a3 was 2.98:1 on the paper, below even the 3:1 for large text;
# #66707d is 4.89:1 (WCAG AA), measured on the prototype page of 2026-11-10
SIGNATURE_INK, TELEGRAM_BLUE = "#66707d", "#2aabee"
QUOTE_INK, QUOTE = "#5f6b7a", 13          # the closing note: grey and smaller than the solution
CELL, W, H = 5.0, 210.0, 297.0               # mm
LEFT, RIGHT, TOP, BOTTOM = 12.0, 180.0, 10.0, 285.0
# page sizes (mm): W, H, LEFT, RIGHT, TOP, BOTTOM. The fonts keep their size in points, so on a phone,
# where a page is shown as wide as the screen, a narrower page reads larger (prototypes of 2026-11-09)
LAYOUTS = {"a4": (210.0, 297.0, 12.0, 180.0, 10.0, 285.0),
           "a5": (150.0, 212.0, 10.0, 125.0, 10.0, 200.0),
           "phone": (125.0, 222.0, 8.0, 108.0, 10.0, 210.0)}
LAYOUT = "a4"
MARK = "#c8f0b4"                             # the green marker over a key result
PAGE_NUMBERS = True                          # "1/3" in the corner of every page of a longer answer


def set_layout(name):
    """Switch the page size; config "page_layout" picks it."""
    global W, H, LEFT, RIGHT, TOP, BOTTOM, LAYOUT
    W, H, LEFT, RIGHT, TOP, BOTTOM = LAYOUTS[name]
    LAYOUT = name
TEXT, MATH, HEAD1, HEAD2 = 17, 16, 23, 20       # pt; kept at 17 by the owner on 2026-11-10 (prototypes 15-21)
DPI = 150
GRAIN = CELL / 2         # line heights are whole multiples of this (mm)
MIN_LINE = 1.5 * CELL    # height of one ordinary line of text (mm)
PAIR_DISPLAYS = True     # short consecutive display formulas share a line
PAIR_GAP = 4 * CELL      # room between formulas on a shared line (mm)
PARA_GAP = CELL / 2      # empty space after a paragraph
HEAD_GAP = CELL          # empty space before a heading
SPACE = 1.6                                     # mm between words and boxes on a line
MM = 25.4 / DPI                                 # mm per pixel

_ready = False
FALLBACKS = []          # formulas drawn as plain text because mathtext could not parse them


def _setup():
    global _ready
    if _ready:
        return
    hand_file, cyr_file, maths_file = fonts()
    for f in {hand_file, cyr_file, maths_file}:
        font_manager.fontManager.addfont(str(f))
    name = lambda f: font_manager.FontProperties(fname=str(f)).get_name()
    hand, cyrillic, maths = name(hand_file), name(cyr_file), name(maths_file)
    # matplotlib takes each glyph from the first family that has it: Latin from the prose font, Cyrillic
    # from the Cyrillic one, then the formula font, then symbols and DejaVu (қ ғ ҳ, ʻ)
    plt.rcParams.update({"mathtext.fontset": "custom", "mathtext.rm": maths, "mathtext.it": maths,
                         "mathtext.bf": maths, "mathtext.sf": maths, "mathtext.fallback": "stixsans",
                         "font.family": list(dict.fromkeys([hand, cyrillic, maths, "Segoe UI Symbol", "DejaVu Sans"]))})
    _ready = True


DOT_LEADER = "․"     # "one dot leader": a full stop on the baseline, from the next font that has it


def baseline_dots(s):
    """MV Boli draws "." at half the x-height, so "= 1." and "1. Hosilani" read as a multiplication dot
    (prototype of 2026-11-10). Outside $...$ the full stop becomes U+2024, which MV Boli lacks: the
    Cyrillic font (Comic Sans MS) draws it on the baseline. Formulas keep "." (Segoe Print draws it low)."""
    if Path(FONT).name.lower() != "mvboli.ttf" or "." not in s:
        return s
    parts = re.split(r"(\$[^$]*\$)", s)
    return "".join(p if p.startswith("$") else p.replace(".", DOT_LEADER) for p in parts)


def fonts():
    """(prose, Cyrillic, formula) font files; any one missing falls back to the bundled Patrick Hand."""
    pick = lambda f: f if Path(f).exists() else BUNDLED
    return pick(FONT), pick(CYRILLIC_FONT), pick(MATH_FONT)


# ---------- TeX that mathtext does not know ----------
DOUBLE_STRUCK = {c: chr(0x1D538 + i) for i, c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ")}
DOUBLE_STRUCK.update(C="ℂ", H="ℍ", N="ℕ", P="ℙ", Q="ℚ", R="ℝ", Z="ℤ")     # the letters Unicode placed early
REWRITE = [
    (r"\\[dt]?frac", r"\\dfrac"),(r"\\displaystyle|\\textstyle", ""), (r"\\(?:big|Big|bigg|Bigg)[lr]?", ""),
    (r"\\operatorname\{([^{}]*)\}", r"\\mathrm{\1}"), (r"\\text\{([^{}]*)\}", lambda m: r"\mathrm{" + m.group(1).replace(" ", r"\ ") + "}"),
    (r"\\ge(?![a-z])", r"\\geq"), (r"\\le(?![a-z])", r"\\leq"), (r"\\ne(?![a-z])", r"\\neq"),
    (r"\\dots(?![a-z])", r"\\ldots"), (r"\\checkmark", "✓"), (r"\\blacksquare", "■"),
    (r"\\tg(?![a-z])", r"\\mathrm{tg}"), (r"\\ctg(?![a-z])", r"\\mathrm{ctg}"), (r"\\arctg(?![a-z])", r"\\mathrm{arctg}"),
    (r"\\left\.|\\right\.", ""), (r"\\,|\\;|\\!|\\:", r"\\ "),
    (r"\\(?:no)?limits(?![a-z])", ""), (r"\\[lr]vert(?![a-z])", "|"), (r"\\[lr]Vert(?![a-z])", r"\\|"),
    (r"\\pmod\{([^{}]*)\}", r"\\ (\\mathrm{mod}\\ \1)"), (r"\\pmod\s*(\d+|[a-zA-Z])", r"\\ (\\mathrm{mod}\\ \1)"),
    (r"\\bmod(?![a-z])", r"\\ \\mathrm{mod}\\ "), (r"\\&", "&"),
    # mathtext has no \mathbb with a custom font set (oliy_matematika_tv 2746169): the Unicode letters
    (r"\\mathbb\s*(?:\{\s*([A-Z])\s*\}|([A-Z]))", lambda m: DOUBLE_STRUCK[m.group(1) or m.group(2)]),
    # 2026-11-17 (Milliy_Sertifikat_BMBA 1018468: `\iff` and `\lt` made a correct proof a draft; 4 more such drafts
    # since 2026-11-08): logic, comparison and arrow macros that mathtext cannot parse
    (r"\\iff(?![a-zA-Z])", r"\\Longleftrightarrow"), (r"\\impliedby(?![a-zA-Z])", r"\\Longleftarrow"),
    (r"\\implies(?![a-zA-Z])", r"\\Longrightarrow"),
    (r"\\lt(?![a-zA-Z])", "<"), (r"\\gt(?![a-zA-Z])", ">"),
    (r"\\land(?![a-zA-Z])", r"\\wedge"), (r"\\lor(?![a-zA-Z])", r"\\vee"), (r"\\lnot(?![a-zA-Z])", r"\\neg"),
    (r"\\xrightarrow\{([^{}]*)\}", r"\\overset{\1}{\\longrightarrow}"),
    # \buildrel\frown\over{KM} (an arc over letters, Milliy_Sertifikat_BMBA 2418)
    (r"\\buildrel\s*(\\[a-zA-Z]+|[^\s\\])\s*\\over\s*(?:\{([^{}]*)\}|(\S))",
     lambda m: r"\overset{" + m.group(1) + "}{" + (m.group(2) if m.group(2) is not None else m.group(3)) + "}"),
    (r"\\(mathrm|mathbf|mathit|mathsf|mathcal)\s+([A-Za-z0-9])", r"\\\1{\2}"),      # A^{\mathrm T}
    (r"\\textbf\{", r"\\mathbf{"), (r"\\textit\{", r"\\mathit{"), (r"\\textrm\{", r"\\mathrm{"),
    (r"\\hspace\*?\{[^{}]*\}", r"\\ "),
]
ONE = r"(\\[a-zA-Z]+|\{[^{}]*\}|[0-9a-zA-Z])"     # one argument: a command, a group or a single character


def underline_length(group):
    """Script-sized underscores that reach across a group, which is drawn at full size."""
    return max(2, round(1.5 * len(re.sub(r"[\\{}^_]", "", group))))


def unwrap(tex, command, before="", after=""):
    """Replace \\command{...} around a balanced group, which a regex cannot match when the group nests."""
    head = "\\" + command + "{"
    while (start := tex.find(head)) >= 0:
        depth, i = 1, start + len(head)
        while i < len(tex) and depth:
            depth += {"{": 1, "}": -1}.get(tex[i], 0)
            i += 1
        if depth:                                    # an unclosed group: leave it to the plain-text fallback
            break
        group = tex[start + len(head):i - 1]
        tex = tex[:start] + (before(group) if callable(before) else before) + group + after + tex[i:]
    return tex


def braces(tex, command, mark, stack):
    """\\underbrace{x}_{n} and \\overbrace{x}^{n}, which mathtext lacks, become \\underset{n}{x} / \\overset{n}{x}."""
    head = "\\" + command + "{"
    while (start := tex.find(head)) >= 0:
        depth, i = 1, start + len(head)
        while i < len(tex) and depth:
            depth += {"{": 1, "}": -1}.get(tex[i], 0)
            i += 1
        if depth:
            break
        group, label, end = tex[start + len(head):i - 1], "", i
        m = re.match(r"\s*" + re.escape(mark) + r"\s*", tex[i:])
        if m:
            j = i + m.end()
            if j < len(tex) and tex[j] == "{":
                d, k = 1, j + 1
                while k < len(tex) and d:
                    d += {"{": 1, "}": -1}.get(tex[k], 0)
                    k += 1
                if not d:
                    label, end = tex[j + 1:k - 1], k
            elif j < len(tex):
                label, end = tex[j], j + 1
        tex = tex[:start] + ("\\" + stack + "{" + label + "}{" + group + "}" if label else "{" + group + "}") + tex[end:]
    return tex


def _argument(tex, i):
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
        return "{" + m.group() + "}", i + m.end()
    return "{" + tex[i] + "}", i + 1


def brace_args(tex, command, count):
    """\\dfrac1{2^{n+1}} -> \\dfrac{1}{2^{n+1}}: mathtext needs every argument in braces
    (Milliy_Sertifikat_BMBA 1014562; a regex could not see past the nested group)."""
    out, pos = [], 0
    for m in re.finditer(r"\\" + command + r"(?![a-zA-Z])", tex):
        if m.start() < pos:
            continue
        i = m.end()
        opt = re.match(r"\s*\[[^\]]*\]", tex[i:]) if command == "sqrt" else None
        head = tex[m.start():i] + (opt.group().strip() if opt else "")
        i += opt.end() if opt else 0
        args = []
        for _ in range(count):
            got = _argument(tex, i)
            if got is None:
                break
            args.append("{" + brace_args(got[0][1:-1], command, count) + "}")     # \dfrac{\dfrac12}{3}
            i = got[1]
        if len(args) < count:
            continue
        out.append(tex[pos:m.start()] + head + "".join(args))
        pos = i
    return "".join(out) + tex[pos:]


def normalize(tex: str) -> str:
    for pat, rep in REWRITE:
        tex = re.sub(pat, rep, tex)
    tex = braces(tex, "underbrace", "_", "underset")
    tex = braces(tex, "overbrace", "^", "overset")
    tex = unwrap(tex, "boxed", "{", "}")      # the braces keep \sim\boxed{x} from becoming \simx
    tex = unwrap(tex, "underline", lambda group: r"\underset{" + r"\_" * underline_length(group) + "}{", "}")
    tex = brace_args(tex, "sqrt", 1)
    tex = brace_args(tex, "dfrac", 2)
    # spacing at either end is lost on strip() and would leave a lone "\" that escapes the closing $
    return re.sub(r"^(?:\s|\\ )+|(?:\s|\\ )+$", "", tex)


MATRIX = re.compile(r"\\begin\{((?:pmatrix|vmatrix|bmatrix|matrix|cases)(?:\|\d+)?)\}(.*?)\\end\{\1\}", re.S)
ARRAY = re.compile(r"(?:\\left\s*([(\[|])\s*)?\\begin\{array\}(?:\{([^{}]*)\})?(.*?)\\end\{array\}"
                   r"(?:\s*\\right\s*[)\]|])?", re.S)
ARRAY_KIND = {"(": "pmatrix", "[": "bmatrix", "|": "vmatrix", None: "matrix"}


def arrays_to_matrices(tex):
    """\\begin{array}{ccc|c} becomes a matrix kind that remembers its bar: "pmatrix|3" is three columns before it."""
    def convert(m):
        spec = (m.group(2) or "").strip().strip("|")
        bar = len(re.sub(r"[^a-z]", "", spec.split("|")[0])) if "|" in spec else 0
        kind = ARRAY_KIND[m.group(1)] + (f"|{bar}" if bar else "")
        return "\\begin{" + kind + "}" + m.group(3).replace("\\hline", "") + "\\end{" + kind + "}"
    return ARRAY.sub(convert, tex)


# ---------- boxes: measured pieces placed on a line ----------
class Page:
    def __init__(self, date=""):
        self.fig = plt.figure(figsize=(W / 25.4, H / 25.4), dpi=DPI)
        self.ax = self.fig.add_axes([0, 0, 1, 1])
        self.ax.set_xlim(0, W); self.ax.set_ylim(H, 0); self.ax.axis("off")
        self.fig.patch.set_facecolor("#fdfcf6")
        for x in range(0, int(W) + 1, int(CELL)):
            self.ax.axvline(x, color=GRID, lw=0.45, zorder=0)
        for y in range(0, int(H) + 1, int(CELL)):
            self.ax.axhline(y, color=GRID, lw=0.45, zorder=0)
        self.ax.axvline(RIGHT + 3, color=MARGIN, lw=1.1, zorder=1)
        if date:
            self.ax.text(RIGHT - 1, TOP - 2, baseline_dots(date), fontsize=16, color=INK, ha="right", va="baseline")
        if SIGNATURE:
            self.signature(SIGNATURE)
        self.renderer = self.fig.canvas.get_renderer()

    def signature(self, text):
        """Grey "[Telegram icon] @menarzullayev" in the bottom right corner, below the writing area, so a page
        passed on elsewhere still names its source (owner decision of 2026-11-09)."""
        y = (BOTTOM + H) / 2 + 1.0
        t = self.ax.text(RIGHT - 1, y, text, fontsize=10, color=SIGNATURE_INK, ha="right", va="center",
                         fontfamily="DejaVu Sans", zorder=3,
                         bbox=dict(boxstyle="round,pad=0.2", fc="#fdfcf6", ec="none"))
        width = t.get_window_extent(self.fig.canvas.get_renderer()).width * MM
        cx, r = RIGHT - 1 - width - 3.2, 2.3
        self.ax.add_patch(plt.Circle((cx, y), r + 0.6, color="#fdfcf6", zorder=2))
        self.ax.add_patch(plt.Circle((cx, y), r, color=TELEGRAM_BLUE, zorder=3))
        # the paper plane: a white arrow-head pointing right and slightly up (y grows downwards here)
        plane = [(cx - 1.35, y + 0.15), (cx + 1.45, y - 1.05), (cx + 0.7, y + 1.25), (cx - 0.05, y + 0.55)]
        self.ax.add_patch(plt.Polygon(plane, closed=True, color="white", zorder=4))
        fold = [(cx - 0.05, y + 0.55), (cx + 1.45, y - 1.05), (cx + 0.15, y + 1.05)]
        self.ax.add_patch(plt.Polygon(fold, closed=True, color="#cfe3f4", zorder=5))

    def measure(self, s, size):
        t = self.ax.text(0, 0, s, fontsize=size)
        try:
            bb = t.get_window_extent(self.renderer)
        finally:
            t.remove()      # left on the page, a formula that failed here would fail again when the page is saved
        return bb.width * MM, bb.height * MM


class Text:
    mark = False                                 # a key result: drawn over a green marker stroke

    def __init__(self, page, s, size, colour=INK):
        s = baseline_dots(s)
        self.s, self.size, self.colour = s, size, colour
        try:
            self.w, self.h = page.measure(s, size)
        except Exception:                            # a formula mathtext still cannot parse: show it plainly
            FALLBACKS.append(s)
            self.s = s.replace("$", "")
            self.w, self.h = page.measure(self.s, size)
        if "$" not in self.s:
            # plain words: one height for the font, so a word with g or y does not make its line taller
            self.h = page.measure("Ag", size)[1]

    def draw(self, page, x, cy, rnd):
        if self.mark:
            page.ax.add_patch(plt.Rectangle((x - 0.8, cy - 0.42 * self.h), self.w + 1.6 + SPACE * 0.6,
                                            0.84 * self.h, color=MARK, zorder=2, lw=0))
        page.ax.text(x, cy, self.s, fontsize=self.size, color=self.colour, ha="left", va="center",
                     rotation=rnd.uniform(-0.4, 0.4), rotation_mode="anchor", zorder=3)


class Gap:
    """Empty room between two formulas that share a line."""
    s, h = "", 0.0

    def __init__(self, w):
        self.w = w

    def draw(self, page, x, cy, rnd):
        pass


class Matrix:
    def __init__(self, page, kind, body, size, colour=INK):
        self.kind, _, bar = kind.partition("|")
        self.bar = int(bar or 0)
        self.size, self.colour = size, colour
        rows = [r for r in re.split(r"\\\\", body) if r.strip()]
        self.cells = [[Text(page, f"${normalize(c)}$" if c.strip() else " ", size, colour) for c in r.split("&")]
                      for r in rows]
        n = max(len(r) for r in self.cells)
        self.colw = [max((r[j].w for r in self.cells if j < len(r)), default=0) for j in range(n)]
        self.rowh = max(max(c.h for c in r) for r in self.cells) + 1.6
        self.pad, self.gap = 2.2, 3.0
        self.w = sum(self.colw) + self.gap * (n - 1) + 2 * self.pad
        self.h = self.rowh * len(self.cells) + 1.0

    def draw(self, page, x, cy, rnd):
        top, bot = cy - self.h / 2, cy + self.h / 2
        ax, kw = page.ax, dict(color=self.colour, lw=1.0, zorder=3)
        if self.kind == "vmatrix":
            ax.plot([x + 0.4, x + 0.4], [top, bot], **kw)
            ax.plot([x + self.w - 0.4, x + self.w - 0.4], [top, bot], **kw)
        elif self.kind in ("pmatrix", "bmatrix"):
            ys = [top + (bot - top) * i / 20 for i in range(21)]
            bow = lambda y: 1.4 * (1 - ((2 * (y - top) / (bot - top)) - 1) ** 2)
            if self.kind == "pmatrix":
                ax.plot([x + 1.6 - bow(y) for y in ys], ys, **kw)
                ax.plot([x + self.w - 1.6 + bow(y) for y in ys], ys, **kw)
            else:
                for edge, d in ((x + 0.4, 1.2), (x + self.w - 0.4, -1.2)):
                    ax.plot([edge + d, edge, edge, edge + d], [top, top, bot, bot], **kw)
        elif self.kind == "cases":
            ax.text(x, cy, "{", fontsize=self.size * len(self.cells) * 0.9, color=self.colour, va="center")
        if 0 < self.bar < len(self.colw):
            at = x + self.pad + sum(self.colw[:self.bar]) + self.gap * (self.bar - 0.5)
            ax.plot([at, at], [top, bot], **kw)
        for i, row in enumerate(self.cells):
            yy = top + 0.5 + self.rowh * (i + 0.5)
            xx = x + self.pad
            for j, c in enumerate(row):
                off = (self.colw[j] - c.w) / 2 if self.kind != "cases" else 0
                c.draw(page, xx + off, yy, rnd)
                xx += self.colw[j] + self.gap


def math_boxes(page, tex, size, colour=INK):
    """A formula as boxes: matrices drawn by hand, everything between them by mathtext."""
    out, pos = [], 0
    tex = arrays_to_matrices(tex)
    for m in MATRIX.finditer(tex):
        seg = normalize(tex[pos:m.start()])
        if seg:
            out.append(Text(page, f"${seg}$", size, colour))
        out.append(Matrix(page, m.group(1), m.group(2), size, colour))
        pos = m.end()
    seg = normalize(tex[pos:])
    if seg:
        out.append(Text(page, f"${seg}$", size, colour))
    return out


INLINE = re.compile(r"(?<!\$)\$(?!\$)([^$\n]+?)\$(?!\$)")


MARKED = re.compile(r"==(.+?)==")


def inline_boxes(page, text, size, colour=INK):
    """Words and inline formulas of a paragraph, each a box to be wrapped. A key result written as
    ==...== is drawn over a green marker stroke."""
    if MARKED.search(text):
        out, pos = [], 0
        for m in MARKED.finditer(text):
            out += inline_boxes(page, text[pos:m.start()], size, colour)
            for b in inline_boxes(page, m.group(1), size, colour):
                b.mark = True
                out.append(b)
            pos = m.end()
        return out + inline_boxes(page, text[pos:], size, colour)
    out = []
    pos = 0
    text = re.sub(r"\*\*|__|`", "", text)
    for m in INLINE.finditer(text):
        out += [Text(page, w, size, colour) for w in text[pos:m.start()].split()]
        out += math_boxes(page, m.group(1), size * INLINE_MATH_SCALE, colour)
        pos = m.end()
    out += [Text(page, w, size, colour) for w in text[pos:].split()]
    return out


# ---------- the document ----------
def blocks(markdown):
    """(kind, payload) blocks from the reply's Markdown."""
    text = re.sub(r"</?details>|\{\{figure(?:\s+\d)?\}\}", "", markdown)
    text = re.sub(r"<summary>(.*?)</summary>", r"### \1", text)
    out = []
    for raw in re.split(r"\n\s*\n", text):
        b = raw.strip()
        if not b:
            continue
        if b.startswith("<table"):
            rows = [[re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<t[hd]>(.*?)</t[hd]>", r)]
                    for r in re.findall(r"<tr>(.*?)</tr>", b)]
            out.append(("table", rows))
            continue
        img = re.fullmatch(r"!\[([^\]]*)\]\(tg://photo\?id=[fp](\d+)\)", b)
        if img:
            out.append(("image", int(img.group(2))))
            continue
        for line in b.splitlines() if not b.startswith("$$") else [b]:
            line = line.rstrip()
            if not line or re.fullmatch(r"\s*(?:-{3,}|\*{3,}|_{3,})\s*", line):   # empty, or a --- rule
                continue
            h = re.match(r"(#{1,3})\s+(.*)", line)
            d = re.fullmatch(r"\$\$(.+?)\$\$", line.strip(), re.S)
            if h:
                out.append(("head%d" % len(h.group(1)), h.group(2).strip()))
            elif line.lstrip().startswith(">"):
                out.append(("quote", line.lstrip()[1:].strip()))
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
    def __init__(self, out_stem, date="", figures=None, seed=1, answer_on_new_page=False):
        _setup()
        self.out_stem, self.date, self.figures = Path(out_stem), date, figures or {}
        self.rnd = random.Random(seed)
        self.pages, self.page, self.y = [], None, 0.0
        self.finished, self.title = [], ""
        self.answer_top = None
        self.answer_split = False                  # the boxed answer ran over a page break
        self.answer_on_new_page = answer_on_new_page
        self.new_page()

    def new_page(self):
        in_answer = self.answer_top is not None
        if self.page:
            self.finish_page()
        self.page = Page(self.date if not self.finished else "")
        self.y = TOP + CELL
        if in_answer:                              # the box goes on around the rest of the answer
            self.answer_split = True
            self.answer_top = self.y
            self.last_right = 0.0

    def finish_page(self):
        self.close_answer()
        self.finished.append(self.page)          # saved at the end, when the number of pages is known

    def save_all(self):
        """Number the pages of a longer answer ("2/3", with the problem's title from page 2 on) and save."""
        total = len(self.finished)
        for n, page in enumerate(self.finished, 1):
            if PAGE_NUMBERS and total > 1:
                page.ax.text(RIGHT - 1, TOP - 2 + (5 if n == 1 and self.date else 0), f"{n}/{total}",
                             fontsize=13, color=SIGNATURE_INK, ha="right", va="baseline", fontfamily="DejaVu Sans")
                if n > 1 and self.title:
                    title = self.title if len(self.title) <= 60 else self.title[:59] + "…"
                    page.ax.text(LEFT, TOP - 2, title, fontsize=11, color=SIGNATURE_INK, ha="left",
                                 va="baseline", fontfamily="DejaVu Sans")
            path = self.out_stem.with_name(f"{self.out_stem.name}_{n}.png")
            page.fig.savefig(path, dpi=DPI, facecolor=page.fig.get_facecolor())
            plt.close(page.fig)
            self.pages.append(path)

    def room(self, h):
        if self.y + h > BOTTOM:
            self.new_page()

    def line(self, boxes, indent=0.0):
        """Place boxes on as many lines as needed; line heights are whole multiples of GRAIN."""
        if not boxes:
            return
        space = SPACE
        width = RIGHT - LEFT - indent
        rows, cur, w = [], [], 0.0
        for b in boxes:
            stuck = getattr(b, "s", "") in PUNCTUATION   # a lone : or . stays with the word before it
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
            self.last_bottom = cy + h / 2              # where the ink of this line ends

    def quote(self, text):
        """A grey note with a bar on its left, like a Telegram quote."""
        self.y += PARA_GAP
        page, top = self.page, self.y
        self.line(inline_boxes(self.page, text, QUOTE, QUOTE_INK), indent=CELL)
        if self.page is page:                   # the bar is skipped when the note ran onto a new page
            self.page.ax.plot([LEFT + CELL / 3] * 2, [top + 1.0, self.y - 1.0], color=QUOTE_INK, lw=1.6)

    def close_answer(self):
        if self.answer_top is not None and self.page:
            right = min(RIGHT, getattr(self, "last_right", RIGHT))
            self.page.ax.add_patch(plt.Rectangle((LEFT - 2, self.answer_top), right - LEFT + 3,
                                                 self.y - self.answer_top, fill=False, ec=RED, lw=1.2, zorder=3))
        self.answer_top = None

    def fitted(self, tex, colour):
        """The formula's boxes at the largest size (MATH or less) that fits one line, and their width."""
        size = MATH
        while True:
            boxes = math_boxes(self.page, tex, size, colour)
            total = sum(b.w for b in boxes) + SPACE * (len(boxes) - 1)
            if total <= RIGHT - LEFT - CELL or size <= 10:
                return boxes, total
            size -= 1

    def display(self, tex, colour):
        self.displays([tex], colour)

    def displays(self, texs, colour):
        """Consecutive display formulas; short ones share a line, side by side, as in a notebook."""
        width = RIGHT - LEFT - CELL
        row, used = [], 0.0
        for tex in texs:
            boxes, w = self.fitted(tex, colour)
            # "=…", "+…": the previous formula goes on; it follows it closely or starts the next line
            more = tex.lstrip()[:1] in ("=", "+", "-") or tex.lstrip().startswith(("\\cdot", "\\Rightarrow"))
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

    def table(self, rows, colour):
        cell = lambda c: INLINE.sub(lambda m: "$" + normalize(m.group(1)) + "$", c)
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

    def image(self, n):
        path = self.figures.get(n)
        if not path or not Path(path).exists():
            return
        try:
            img = plt.imread(str(path))
        except Exception:                   # a broken drawing is left out, the pages still get written
            FALLBACKS.append(f"image {path}")
            return
        h_px, w_px = img.shape[:2]
        w = min(RIGHT - LEFT - 2 * CELL, 140.0)
        h = w * h_px / w_px
        tallest = min(120.0, 0.45 * (BOTTOM - TOP))        # a fixed 120 mm pushed it off a small page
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

    def write(self, markdown):
        self.title = next((p for k, p in blocks(markdown) if k == "head1"), "")
        self.title = re.sub(r"\$[^$]*\$|\*\*|==", "", self.title).strip()   # the page header has no formula
        answer = False
        merged = []                     # consecutive display formulas travel together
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
                    self.new_page()                 # the second pass: the answer starts a page of its own
                boxes = inline_boxes(self.page, payload, size)
                self.room(3 * CELL)
                top = self.y
                self.line(boxes)
                if kind != "head3":
                    right = LEFT + sum(b.w for b in boxes) + SPACE * (len(boxes) - 1)
                    under = min(self.last_bottom + 0.4, self.y - 0.4)     # just under the letters
                    self.page.ax.plot([LEFT, min(right, RIGHT)], [under, under - 0.2], color=INK, lw=0.9)
                if answer:
                    self.answer_top = self.y
                    self.last_right = 0.0           # the box fits the answer, not the widest line so far
                continue
            if kind == "quote":
                self.close_answer()             # the note is not part of the boxed answer
                answer = False
                self.quote(payload)
                continue
            colour = RED if answer else INK
            if kind == "displays":
                self.displays(payload, colour)
            elif kind == "para":
                self.line(inline_boxes(self.page, payload, TEXT, colour))
                if not payload.startswith("• "):
                    self.y += PARA_GAP                 # empty space after a paragraph, not inside a list
            elif kind == "table":
                self.table(payload, colour)
            elif kind == "image":
                self.image(payload)
        self.finish_page()
        self.save_all()
        return self.pages


def combine(pages, per_image=4, columns=2):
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
        group = [Image.open(p).convert("RGB") for p in pages[k:k + per_image]]
        w, h = group[0].size
        cols = min(columns, len(group))
        rows = math.ceil(len(group) / cols)
        gap = 12
        sheet = Image.new("RGB", (cols * w + (cols - 1) * gap, rows * h + (rows - 1) * gap), "#d9dde3")
        for i, im in enumerate(group):
            sheet.paste(im.resize((w, h)), ((i % cols) * (w + gap), (i // cols) * (h + gap)))
        path = pages[k].with_name(f"{pages[k].stem}_set{k // per_image + 1}.png")
        sheet.save(path)
        out.append(path)
    return out


def render(markdown, out_stem, date="", figures=None, seed=1):
    """Write the reply as notebook pages; return the PNG paths, one per page.

    The boxed answer is kept on one page: when it ran over a page break ("b) 840 kJ" alone on the last
    page, icc_kimyo_guruh 2649826, 2026-11-12), the pages are written again with the answer starting a new
    page. An answer longer than a page still breaks, with the box drawn on every page it covers."""
    mark = len(FALLBACKS)
    first = Writer(out_stem, date, figures, seed)
    pages = first.write(markdown)
    if not first.answer_split:
        return pages
    del FALLBACKS[mark:]                            # the second pass reports the same formulas again
    second = Writer(out_stem, date, figures, seed, answer_on_new_page=True)
    again = second.write(markdown)
    for p in set(pages) - set(again):               # a page the first pass needed and the second does not
        Path(p).unlink(missing_ok=True)
    return again
