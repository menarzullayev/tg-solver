"""Mobile-width lint for Telegram rich messages, and a splitter for long ones.

Telegram does not wrap formulas or tables, so anything wider than a phone screen forces
horizontal scrolling. The limits below encode the layout that was confirmed on a phone.
"""
import re

MAX_FORMULA_CHARS = 30      # visible characters in a formula without a matrix
MAX_MATRIX_COLS = 4
MAX_AROUND_MATRIX = 14      # visible characters next to a matrix in the same block
MAX_CODE_LINE = 38
TELEGRAM_LIMIT = 3800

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
            problems.append(f"line {n}: table row (tables scroll on phones)")
        if line.count("$$") == 1:
            problems.append(f"line {n}: $$ block must open and close on one line")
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


def split_message(text: str, limit: int = TELEGRAM_LIMIT) -> list:
    """Split on blank lines so no part exceeds Telegram's message size."""
    parts, cur = [], ""
    for para in text.split("\n\n"):
        if cur and len(cur) + len(para) + 2 > limit:
            parts.append(cur)
            cur = para
        else:
            cur = f"{cur}\n\n{para}" if cur else para
    if cur:
        parts.append(cur)
    return parts
