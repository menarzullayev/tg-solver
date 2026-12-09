"""Deterministic layout fixes for the phone-width lint (no model, no cost, cannot change a value).

Port of the proven oliy-matematika-tv `aisolver/autofix.py`, hardened for this service. Only DISPLAY formulas that stand
alone on their line, and long INLINE formulas in prose, are touched. A too-wide formula is cut at top-level
relation/operator positions into several single-line `$$` blocks; every block after the first starts with the operator
(`$$=...$$`, `$$+...$$`), as the format rules prescribe.
SAFETY PROPERTY (enforced, tested): the pieces concatenated give back the original formula text exactly (whitespace and
pure spacing commands ignored). If a block cannot be cut safely it is left unchanged and the model-based repair runs.
Never touched: code fences, headings, Markdown/HTML table rows, matrices, text with an unbalanced `$$`.
"""

import re
from typing import Any, cast

from tgsolver.modules.checks.domain.lint import INLINE, MATRIX, MAX_FORMULA_CHARS, visible_len

REL = (r"\Longrightarrow", r"\Rightarrow", r"\approx", r"\equiv", r"\Leftrightarrow", r"\iff", r"=")
OPEN, CLOSE = "{([", "})]"
_ESC_DOLLAR = "\x00"  # an escaped dollar is a character, not a formula (same rule as lint.lint)


def _depth_walk(body: str) -> Any:
    r"""Yield (index, depth) for every character that can start a token at that depth (depth over {}, (), [] and \left...\right).
    A LaTeX command (`\frac`, `\,`, `\{`) is yielded once at its backslash and skipped as a whole: no cut and no depth change inside it."""
    depth = 0
    i = 0
    n = len(body)
    while i < n:
        if body.startswith(r"\left", i):
            yield i, depth
            depth += 1
            i += 5
            continue
        if body.startswith(r"\right", i):
            depth = max(0, depth - 1)
            yield i, depth
            i += 6
            continue
        ch = body[i]
        if ch == "\\":
            yield i, depth
            i += 1
            if i < n and body[i].isalpha():
                while i < n and body[i].isalpha():
                    i += 1
            else:
                i += 1  # escaped single char: \, \; \{ \} \ ...
            continue
        yield i, depth
        if ch in OPEN:
            depth += 1
        elif ch in CLOSE:
            depth = max(0, depth - 1)
        i += 1


def _cuts(body: str, level: int) -> Any:
    """Cut positions (index where a NEW piece starts) at depth 0 for the given priority level."""
    cuts = []
    for i, d in _depth_walk(body):
        if d != 0 or i == 0:
            continue
        if level == 1:
            for rel in REL:
                if body.startswith(rel, i):
                    if rel == "=" and body[i - 1] in "<>!:\\":  # part of <=, >=, !=, :=
                        break
                    cuts.append(i)
                    break
        elif level == 2:
            if (
                body[i] in "+-"
                and body[:i].strip()
                and body[:i].rstrip()[-1] not in "=(+-*/^_,{"
                and not body[:i].rstrip().endswith("\\")
            ):
                cuts.append(i)
        else:  # level 3: after a top-level comma (lists): the next piece starts after the comma and the following spacing
            if body[i] == ",":
                j = i + 1
                while j < len(body) and body[j] in " \\,;":
                    j += 1
                # keep "\ " / "\," spacing commands with the comma
                if j < len(body):
                    cuts.append(j)
    return sorted(set(cuts))


_SPACING = r"(?:\\[ ,;:!]|\\quad|\\qquad)"
_LEAD_SPACE = re.compile(r"^(?:\s|" + _SPACING + r")+")
_TRAIL_SPACE = re.compile(r"(?:\s|" + _SPACING + r")+$")


def _vl(p: str) -> int:
    """Visible width of a piece as it will be shown (edge spacing is dropped)."""
    return visible_len(_LEAD_SPACE.sub("", _TRAIL_SPACE.sub("", p.strip())))


def _greedy(body: str, cuts: Any) -> Any:
    pieces, start, cur = [], 0, ""
    bounds = [*cuts, len(body)]
    for b in bounds:
        seg = body[start:b]
        if cur and _vl(cur + seg) > MAX_FORMULA_CHARS:
            pieces.append(cur)
            cur = seg
        else:
            cur += seg
        start = b
    if cur:
        pieces.append(cur)
    return pieces


def _norm(t: str) -> str:
    return re.sub(r"\s+", "", re.sub(_SPACING, "", t))


def split_formula(body: str) -> Any:
    """Return a list of pieces (each <= MAX_FORMULA_CHARS) whose concatenation equals `body`, or None if impossible."""
    body = body.strip()
    if (
        visible_len(body) <= MAX_FORMULA_CHARS
        or MATRIX.search(body)
        or "\\begin" in body
        or "\\\\" in body
        or "$" in body
        or "\n" in body
    ):
        return None
    pieces = [body]
    for level in (1, 2, 3):
        nxt = []
        for p in pieces:
            if _vl(p) <= MAX_FORMULA_CHARS:
                nxt.append(p)
                continue
            cuts = _cuts(p, level)
            nxt.extend(_greedy(p, cuts) if cuts else [p])
        pieces = nxt
        if all(_vl(p) <= MAX_FORMULA_CHARS for p in pieces):
            break
    if any(_vl(p) > MAX_FORMULA_CHARS for p in pieces):
        return None
    out = []
    for k, p in enumerate(pieces):
        p = _TRAIL_SPACE.sub("", p)  # first: `strip()` would leave a dangling `\` of a `\ ` command
        if k:  # spacing commands at a piece start only add blank space; a block starts clean
            p = _LEAD_SPACE.sub("", p)
        p = p.strip()
        if p:
            out.append(p)
    # the safety property: nothing lost, nothing added (whitespace and pure spacing commands ignored)
    if _norm("".join(out)) != _norm(body):
        return None
    if any(
        (len(x) - len(x.rstrip("\\"))) % 2 for x in out
    ):  # a dangling backslash would escape the closing $$
        return None
    return out


_PUNCT_AFTER = re.compile(r"^[\s.,;:]*")
_WORDY = re.compile(
    r"(?<![\\A-Za-z])[A-Za-z]{4,}"
)  # a prose word between two stray `$` signs is not a formula


def _skip_line(stripped: str) -> bool:
    return stripped.startswith(("#", "<", "|"))


def lift_inline(text: str) -> tuple[Any, ...]:
    """A too-wide INLINE formula `$...$` in prose is lifted out of the sentence into its own display block(s) (split).
    Text before/after stays as separate lines; only sentence punctuation right after the formula is dropped (a display block ends itself).
    The formula text itself is never altered. Headings, table/HTML rows, `$$` lines, matrices, formulas that cannot be
    split and prose that merely sits between two currency-like `$` signs are left alone."""
    out, lifted = [], 0
    for line in text.split("\n"):
        if _skip_line(line.strip()) or "$$" in line:
            out.append(line)
            continue
        pos, parts = 0, []
        for m in INLINE.finditer(line):
            body = m.group(1).strip()
            if MATRIX.search(body) or visible_len(body) <= MAX_FORMULA_CHARS or _WORDY.search(body):
                continue
            pieces = split_formula(body)
            if not pieces:
                continue
            before = line[pos : m.start()].strip()
            if before:
                parts.append(before)
            parts.append("\n\n".join(f"$${x}$$" for x in pieces))
            pos = m.end()
            pos += cast("re.Match[str]", _PUNCT_AFTER.match(line[pos:])).end()
            lifted += 1
        if not parts:
            out.append(line)
            continue
        rest = line[pos:].strip()
        if rest:
            parts.append(rest)
        out.append("\n\n".join(parts))
    return "\n".join(out), lifted


_MULTI = re.compile(r"^[ \t]*\$\$[ \t]*\n(.+?)\n[ \t]*\$\$[ \t]*$", re.S | re.M)


def join_multiline_blocks(text: str) -> str:
    """`$$` alone on a line ... `$$` alone on a line  ->  one-line `$$...$$` (the rule: a block opens and closes on one line)."""

    def fix(m: Any) -> Any:
        if "$$" in m.group(1):
            return m.group(0)
        inner = " ".join(x.strip() for x in m.group(1).strip().splitlines() if x.strip())
        return f"$${inner}$$"

    return _MULTI.sub(fix, text)


_ALONE = re.compile(r"\s*\$\$(.+?)\$\$\s*")


def _split_blocks(text: str, changes: list[str]) -> str:
    out = []
    for line in text.split("\n"):
        m = _ALONE.fullmatch(line)
        pieces = split_formula(m.group(1)) if m and "$$" not in m.group(1) else None
        if m is None or not pieces or len(pieces) < 2:
            out.append(line)
            continue
        changes.append(f"split a {visible_len(m.group(1))}-char formula into {len(pieces)} blocks")
        out.append("\n\n".join(f"$${p}$$" for p in pieces))
    return "\n".join(out)


def _fix_run(run: str, changes: list[str]) -> str:
    if run.count("$$") % 2:
        return run
    fixed = join_multiline_blocks(run)
    if fixed != run:
        changes.append("joined multi-line $$ block")
    fixed, n_lift = lift_inline(fixed)
    if n_lift:
        changes.append(f"lifted {n_lift} long inline formula(s) into display blocks")
    return _split_blocks(fixed, changes)


def _segments(text: str) -> Any:
    """[(protected, text)] runs: code fences, headings and table rows are protected and never edited."""
    runs: list[tuple[bool | None, str]] = []
    cur: list[str] = []
    kind: bool | None = None
    in_code = False
    for line in text.split("\n"):
        s = line.strip()
        fence = s.startswith("```")
        prot = in_code or fence or _skip_line(s)
        if cur and prot != kind:
            runs.append((kind, "\n".join(cur)))
            cur = []
        cur.append(line)
        kind = prot
        if fence:
            in_code = not in_code
    if cur:
        runs.append((kind, "\n".join(cur)))
    return runs


def autofix(text: str) -> tuple[Any, ...]:
    """Return (fixed_text, changes). `changes` lists what was done; empty list = text unchanged."""
    if not text or "$" not in text:
        return text, []
    masked = text.replace("\\$", _ESC_DOLLAR)
    if masked.count("$$") % 2:  # unbalanced: pairing is unknowable, touch nothing
        return text, []
    changes: list[str] = []
    parts = [(run if prot else _fix_run(run, changes)) for prot, run in _segments(masked)]
    fixed = "\n".join(parts).replace(_ESC_DOLLAR, "\\$")
    if fixed == text:
        return text, []
    return fixed, changes


def autofix_stats(before_problems: Any, after_problems: Any, changes: Any) -> dict[str, Any]:
    """Pure counters for the live statistics (no I/O): 0/1 flags that can be summed over replies."""
    before, after = list(before_problems or []), list(after_problems or [])
    return {
        "lint_failed_before": int(bool(before)),
        "fixed_by_autofix": int(bool(before) and not after and bool(changes)),
        "still_failing": int(bool(after)),
        "problems_before": len(before),
        "problems_after": len(after),
        "changes": len(changes or []),
    }
