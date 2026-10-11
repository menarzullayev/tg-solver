"""Mobile-width lint for Telegram rich messages, and a splitter for long ones.

Telegram does not wrap formulas or tables, so anything wider than a phone screen forces
horizontal scrolling. The limits below encode the layout that was confirmed on a phone.
"""
import re

MAX_FORMULA_CHARS = 30      # visible characters in a formula without a matrix
MAX_MATRIX_COLS = 4
MAX_AROUND_MATRIX = 14      # visible characters next to a matrix in the same block
MAX_CODE_LINE = 38
MAX_DETAILS = 5              # four of the solver's own, plus the full statement the service adds
STATEMENT_TITLE = "To'liq shart (model o'qigani)"
MAX_TABLES, MAX_TABLE_COLS, MAX_TABLE_ROWS = 3, 6, 10
MAX_TABLE_ROW_CHARS = 26    # visible characters in one row, all cells together
TABLE_OPEN = ("<table bordered compact>", "<table compact>")
TABLE_ROW = re.compile(r"<tr>((?:<t[hd]>[^<>]*</t[hd]>)+)</tr>")
TABLE_CELL = re.compile(r"<t[hd]>([^<>]*)</t[hd]>")
MAX_SUMMARY_CHARS = 32
TELEGRAM_LIMIT = 20000     # rich messages: a 19 909-character one was accepted on 2026-10-10
FIGURE_MARK = "{{figure}}"
FIGURE_REF = "tg://photo?id=p1"   # how rich Markdown refers to the first uploaded photo

BLOCK = re.compile(r"\$\$(.+?)\$\$", re.S)
INLINE = re.compile(r"(?<!\$)\$(?!\$)([^$\n]+?)\$(?!\$)")
MATRIX = re.compile(r"\\begin\{(\w*matrix|array)\}(.*?)\\end\{\1\}", re.S)


def visible_len(tex: str) -> int:
    """Rough rendered width of a LaTeX fragment, in characters."""
    t = re.sub(r"\\(left|right|,|;|!|quad|qquad| )", "", tex)
    t = re.sub(r"\\(frac|dfrac|tfrac)", "", t)
    t = re.sub(r"\\[a-zA-Z]+", "x", t)       # \Delta, \cdot, \alpha -> one glyph
    t = re.sub(r"[{}_^\s&]", "", t)
    return len(t)


def lint(text: str) -> list:
    """Return a list of problems; empty means the message fits a phone screen."""
    problems = []
    text = text.replace("\\$", "")              # an escaped dollar is a character, not a formula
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
            problems.append(f"line {n}: Markdown table row (not compact; use <table bordered compact>)")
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


def lint_tables(text: str) -> list:
    """Compact HTML tables: the only table form that stays narrow on a phone."""
    problems, rows, tables, start = [], None, 0, 0
    for n, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if rows is None:
            if s.startswith("<table"):
                if s not in TABLE_OPEN:
                    problems.append(f"line {n}: a table must start with {TABLE_OPEN[0]} alone on its line")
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
            problems.append(f"line {n}: each table row is one line: <tr><th>..</th><td>..</td></tr>, "
                            "and cells may not contain < or > (write intervals such as (−∞; 1))")
            continue
        cells = TABLE_CELL.findall(s)
        if any("$$" in c or c.count("$") % 2 for c in cells):
            problems.append(f"line {n}: in a table cell use inline $...$ only, opened and closed in the cell")
        if sum(cell_width(c) for c in cells) > MAX_TABLE_ROW_CHARS:
            problems.append(f"line {n}: table row wider than {MAX_TABLE_ROW_CHARS} characters")
        rows.append(cells)
    if rows is not None:
        problems.append("unclosed <table>")
    if tables > MAX_TABLES:
        problems.append(f"more than {MAX_TABLES} tables")
    return problems


def lint_details(text: str) -> list:
    """Collapsible sections: well formed, few, and never hiding the answer."""
    problems, depth, opened = [], 0, 0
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
            problems.append(f"line {n}: heading inside <details> (the answer and section titles stay visible)")
    if depth:
        problems.append("unclosed <details>")
    if opened > MAX_DETAILS:
        problems.append(f"more than {MAX_DETAILS} collapsible sections")
    return problems


def blocks_of(text: str) -> list:
    """Blank-line separated blocks, with each <details>...</details> kept whole."""
    out, inside = [], False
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


def escape_plain(text: str) -> str:
    """Plain text made safe to sit inside a rich message, character for character.

    Measured on 2026-10-11: unescaped, `2*3*4` arrives as `234`; with a backslash before each of
    these characters the text arrives unchanged. `<` must NOT be escaped (the backslash would
    show), so a `<` that could open a tag gets a space after it instead.
    """
    text = re.sub(r"([\\*_\[\]`$#|~])", r"\\\1", text)
    text = re.sub(r"<(?=[A-Za-z/!])", "< ", text)
    return "\n\n".join(" ".join(p.split()) for p in re.split(r"\n\s*\n|\n", text) if p.strip())


def place_statement(text: str, statement: str) -> str:
    """Add the task exactly as the model read it, folded away, right after the short statement.

    The reader can open it and compare with the photo: a misread number shows up there.
    """
    statement = escape_plain(statement or "")
    if not statement:
        return text
    blocks = blocks_of(text)
    at = next((i for i, b in enumerate(blocks) if i >= 1 and (b.strip() == FIGURE_MARK or b.lstrip().startswith("## "))),
              min(2, len(blocks)))
    blocks.insert(at, f"<details>\n<summary>{STATEMENT_TITLE}</summary>\n\n{statement}\n\n</details>")
    return "\n\n".join(blocks)


def place_figure(text: str, has_figure: bool, caption: str = "") -> str:
    """Turn the {{figure}} line into an embedded picture, or drop it when there is no picture.

    Without a mark the picture goes after the second block (title, then problem statement).
    """
    blocks = blocks_of(text)
    marked = [i for i, b in enumerate(blocks) if b.strip() == FIGURE_MARK]
    blocks = [b for b in blocks if b.strip() != FIGURE_MARK]
    if not has_figure:
        return "\n\n".join(blocks)
    caption = re.sub(r"[\[\]()\n]", " ", caption).strip()
    at = marked[0] if marked else min(2, len(blocks))
    blocks.insert(at, f"![{caption}]({FIGURE_REF})")
    return "\n\n".join(blocks)


def split_message(text: str, limit: int = TELEGRAM_LIMIT) -> list:
    """Split on blank lines so no part exceeds Telegram's message size."""
    parts, cur = [], ""
    for para in blocks_of(text):
        if cur and len(cur) + len(para) + 2 > limit:
            parts.append(cur)
            cur = para
        else:
            cur = f"{cur}\n\n{para}" if cur else para
    if cur:
        parts.append(cur)
    return parts
