"""Mobile-width lint for Telegram rich messages, and a splitter for long ones.

Telegram does not wrap formulas or tables, so anything wider than a phone screen forces
horizontal scrolling. The limits below encode the layout that was confirmed on a phone.
"""

import re

MAX_FORMULA_CHARS = 30  # visible characters in a formula without a matrix
MAX_MATRIX_COLS = 4
MAX_AROUND_MATRIX = 14  # visible characters next to a matrix in the same block
MAX_CODE_LINE = 38
MAX_DETAILS = 4
MAX_TABLES, MAX_TABLE_COLS, MAX_TABLE_ROWS = 3, 6, 10
MAX_TABLE_ROW_CHARS = 26  # visible characters in one row, all cells together
TABLE_OPEN = ("<table bordered compact>", "<table compact>")
TABLE_ROW = re.compile(r"<tr>((?:<t[hd]>[^<>]*</t[hd]>)+)</tr>")
TABLE_CELL = re.compile(r"<t[hd]>([^<>]*)</t[hd]>")
MAX_SUMMARY_CHARS = 32
TELEGRAM_LIMIT = 20000  # rich messages: a 19 909-character one was accepted on 2026-10-10
FIGURE_MARK = "{{figure}}"
FIGURE_REF = "tg://photo?id=f1"  # figure 1; send() renumbers to the p1, p2 ... the server expects
FIGURE_MARK_RE = re.compile(r"\{\{figure(?:\s+(\d))?\}\}")
# the section a reply must open with, by the language of its group; an Uzbek group is
# answered in the person's own language and script (decision of 2026-11-08), a Russian group
# always in Russian
STATEMENT = {"uz": ("**Shart", "**Шарт", "**Условие"), "ru": ("**Условие",)}

BLOCK = re.compile(r"\$\$(.+?)\$\$", re.S)
INLINE = re.compile(r"(?<!\$)\$(?!\$)([^$\n]+?)\$(?!\$)")
MATRIX = re.compile(r"\\begin\{(\w*matrix|array)\}(.*?)\\end\{\1\}", re.S)


def visible_len(tex: str) -> int:
    """Rough rendered width of a LaTeX fragment, in characters."""
    t = re.sub(r"\\(left|right|,|;|!|quad|qquad| )", "", tex)
    t = re.sub(r"\\(frac|dfrac|tfrac)", "", t)
    t = re.sub(r"\\[a-zA-Z]+", "x", t)  # \Delta, \cdot, \alpha -> one glyph
    t = re.sub(r"[{}_^\s&]", "", t)
    return len(t)


def lint(text: str) -> list[str]:
    """Return a list of problems; empty means the message fits a phone screen."""
    problems: list[str] = []
    text = text.replace("\\$", "")  # an escaped dollar is a character, not a formula
    if text.count("$$") % 2:
        problems.append("unbalanced $$")
    in_code = False
    for n, line in enumerate(text.splitlines(), 1):
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            if len(line) > MAX_CODE_LINE:
                problems.append(f"line {n}: code line longer than {MAX_CODE_LINE} chars")
            continue
        if re.match(r"^\s*\|.*\|\s*$", line):
            problems.append(
                f"line {n}: Markdown table row (not compact; use <table bordered compact>)"
            )
        if line.count("$$") == 1:
            problems.append(f"line {n}: $$ block must open and close on one line")
    problems += lint_details(text) + lint_tables(text)
    for body in BLOCK.findall(text) + INLINE.findall(text):
        short = body.strip()[:40]
        matrices = MATRIX.findall(body)
        if len(matrices) > 1:
            problems.append(f"more than one matrix in one formula: {short}")
        elif matrices:
            first_row = matrices[0][1].split(r"\\")[0]
            if first_row.count("&") + 1 > MAX_MATRIX_COLS:
                problems.append(f"matrix wider than {MAX_MATRIX_COLS} columns: {short}")
            if visible_len(MATRIX.sub("", body)) > MAX_AROUND_MATRIX:
                problems.append(f"too much text beside a matrix: {short}")
        elif visible_len(body) > MAX_FORMULA_CHARS:
            problems.append(f"formula wider than {MAX_FORMULA_CHARS} chars: {short}")
    return problems


def cell_width(cell: str) -> int:
    """Visible width of a table cell: formulas count by what they render, not by their LaTeX."""
    parts = cell.strip().split("$")
    return sum(visible_len(p) if i % 2 else len(p) for i, p in enumerate(parts))


def lint_tables(text: str) -> list[str]:
    """Compact HTML tables: the only table form that stays narrow on a phone."""
    problems: list[str] = []
    rows: list[list[str]] | None = None
    tables, start = 0, 0
    for n, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if rows is None:
            if s.startswith("<table"):
                if s not in TABLE_OPEN:
                    problems.append(
                        f"line {n}: a table must start with {TABLE_OPEN[0]} alone on its line"
                    )
                rows, start, tables = [], n, tables + 1
            elif "</table>" in s or s.startswith(("<tr", "<td", "<th")):
                problems.append(f"line {n}: table markup outside a table")
            continue
        if s == "</table>":
            widths = {len(r) for r in rows}
            if not rows:
                problems.append(f"line {start}: empty table")
            elif len(widths) > 1:
                problems.append(f"line {start}: table rows have different numbers of cells")
            elif max(widths) > MAX_TABLE_COLS:
                problems.append(f"line {start}: table wider than {MAX_TABLE_COLS} columns")
            if len(rows) > MAX_TABLE_ROWS:
                problems.append(f"line {start}: table longer than {MAX_TABLE_ROWS} rows")
            rows = None
            continue
        m = TABLE_ROW.fullmatch(s)
        if not m:
            problems.append(
                f"line {n}: each table row is one line: <tr><th>..</th><td>..</td></tr>, "
                "and cells may not contain < or > (write intervals such as (−∞; 1))"
            )
            continue
        cells = TABLE_CELL.findall(s)
        if any(re.search(r"(?<!\\)\$", c) for c in cells):
            # Telegram shows $...$ inside a table cell as raw text (phone screenshot, 2026-10-31).
            problems.append(
                f"line {n}: no formulas in table cells: Telegram shows $...$ there as raw text; "
                "write plain Unicode such as −62, √14, arccos(2/√7), x²"
            )
        if sum(cell_width(c) for c in cells) > MAX_TABLE_ROW_CHARS:
            problems.append(f"line {n}: table row wider than {MAX_TABLE_ROW_CHARS} characters")
        rows.append(cells)
    if rows is not None:
        problems.append("unclosed <table>")
    if tables > MAX_TABLES:
        problems.append(f"more than {MAX_TABLES} tables")
    return problems


def lint_details(text: str) -> list[str]:
    """Collapsible sections: well formed, few, and never hiding the answer."""
    problems: list[str] = []
    depth, opened = 0, 0
    lines = text.splitlines()
    for n, line in enumerate(lines, 1):
        s = line.strip()
        if "<details" in s or "</details>" in s or "<summary" in s or "</summary>" in s:
            if s == "<details>":
                depth += 1
                opened += 1
                if depth > 1:
                    problems.append(f"line {n}: nested <details>")
                nxt = lines[n].strip() if n < len(lines) else ""
                if not re.fullmatch(r"<summary>[^<>]+</summary>", nxt):
                    problems.append(f"line {n}: <details> must be followed by a one-line <summary>")
                elif len(nxt) - len("<summary></summary>") > MAX_SUMMARY_CHARS:
                    problems.append(f"line {n + 1}: summary longer than {MAX_SUMMARY_CHARS} chars")
            elif s == "</details>":
                depth -= 1
                if depth < 0:
                    problems.append(f"line {n}: </details> without <details>")
                    depth = 0
            elif not re.fullmatch(r"<summary>[^<>]+</summary>", s):
                problems.append(f"line {n}: details/summary tags must stand alone on their line")
        elif depth and re.match(r"#+\s", s):
            problems.append(
                f"line {n}: heading inside <details> (the answer and section titles stay visible)"
            )
    if depth:
        problems.append("unclosed <details>")
    if opened > MAX_DETAILS:
        problems.append(f"more than {MAX_DETAILS} collapsible sections")
    return problems


def blocks_of(text: str) -> list[str]:
    """Blank-line separated blocks, with each <details>...</details> kept whole."""
    out: list[str] = []
    inside = False
    for block in text.split("\n\n"):
        if inside:
            out[-1] += "\n\n" + block
        else:
            out.append(block)
        if block.lstrip().startswith("<details>"):
            inside = True
        if block.rstrip().endswith("</details>"):
            inside = False
    return out


def figure_ref(n: int) -> str:
    return f"tg://photo?id=f{n}"


def place_figures(text: str, figures: dict[int, str]) -> str:
    """Turn each {{figure N}} line into the picture N (figures: number -> caption); drop marks of
    pictures that are missing. A picture without a mark goes after the statement."""
    out: list[str] = []
    placed: set[int] = set()
    for block in blocks_of(text):
        m = FIGURE_MARK_RE.fullmatch(block.strip())
        if not m:
            out.append(block)
            continue
        n = int(m.group(1) or 1)
        if n in figures and n not in placed:
            out.append(f"![{_caption(figures[n])}]({figure_ref(n)})")
            placed.add(n)
    for k, n in enumerate(sorted(set(figures) - placed)):
        out.insert(min(2 + k, len(out)), f"![{_caption(figures[n])}]({figure_ref(n)})")
    return "\n\n".join(out)


def _caption(text: str | None) -> str:
    # only brackets and line breaks could end the ![caption](url) syntax early; parentheses are fine
    return " ".join(re.sub(r"[\[\]]", " ", text or "").split())


def place_figure(text: str, has_figure: bool, caption: str = "") -> str:
    """One picture: the {{figure}} line becomes it, or is dropped when there is no picture."""
    return place_figures(text, {1: caption} if has_figure else {})


SELF_TALK = re.compile(
    r"\b(?:menga|men|meni|mne|мне|я|меня)\b[^.\n]{0,40}?"
    r"(?:berilmagan|ko.rinmadi|ko.rsatilmagan|yuborilmagan|olmadim|bilmayman|aniqlay\s+olmadim"
    r"|не\s+дан\w*|не\s+ви[дж]\w*|не\s+смог\w*|не\s+был\w*\s+дан\w*)",
    re.I,
)


def lint_reply(text: str, language: str = "uz") -> list[str]:
    """lint() plus what every reply must have: the task stated in full near the top, in the
    group's language."""
    problems = lint(text)
    talk = SELF_TALK.search(text)
    if talk:
        # 2026-12-08 review: "variantlar matni menga berilmagan" went out while the options were
        # in the photo
        problems.append(
            f'the reply talks about you or your input ("{talk.group(0)[:60]}"): remove it, '
            "read the material again and state only the solution"
        )
    if not any(b.strip().startswith(STATEMENT[language]) for b in blocks_of(text)[:4]):
        problems.append(
            f"no {STATEMENT[language][0]}.** section near the top: state the complete task, "
            "every given value"
        )
    return problems


def split_message(text: str, limit: int = TELEGRAM_LIMIT) -> list[str]:
    """Split on blank lines so no part exceeds Telegram's message size."""
    parts: list[str] = []
    cur = ""
    for para in blocks_of(text):
        if cur and len(cur) + len(para) + 2 > limit:
            parts.append(cur)
            cur = para
        else:
            cur = f"{cur}\n\n{para}" if cur else para
    if cur:
        parts.append(cur)
    return parts
