"""Re-computing the plain-number equalities a reply writes down (owner decision of 2026-11-10).

"N = \\frac{150\\cdot100}{25} = 600", "600:3 = 200", "1011_2 = 11": wherever two neighbouring sides of an
equality chain are made of numbers only, both are evaluated and must agree within the precision the
reply shows. Anything this cannot read for certain is left alone, so that it never stops a right answer
(the chemistry check of 2026-11-05 stopped four right answers out of four, DECISION-004). Measured on
294 past answers (1870 number equalities) before it was switched on; every rule below that skips
something comes from a false alarm found there:
- a formula that continues the previous block ("$$-\\,14{,}6-28{,}7=589{,}5$$") starts with an operator;
- "20+2=22\\%": a percent sign on one side only is a label;
- "6\\cdot10^{-7}\\ \\text{m}=600\\ \\text{nm}": different units on the two sides;
- "0=2": two bare numbers state a contradiction, they compute nothing;
- "a*b", "(0,2)": a defined operation or a pair of coordinates, not arithmetic;
- "2^{200}=10^{60{,}206}" and other rounded inputs: the inputs' own rounding widens the tolerance.
"""

import math
import re
from typing import Any

SKIP_BLOCK = re.compile(r"\\begin\{(?:[pbvV]?matrix|cases|array|aligned)\}")
SEPARATORS = re.compile(
    r"\\(?:Rightarrow|Leftrightarrow|to|implies|quad|qquad|iff)(?![A-Za-z])|;|\\\\|\\approx|≈|⇒|→"
)
UNIT = re.compile(r"(?:\\[ ,;:!]|\s|~)*(\\(?:text|mathrm)\{[^{}]*\}|°|\\circ)\s*$")
BASED = re.compile(r"\(?([0-9A-Fa-f]+)\)?_\{?\(?(2|8|16|10)\)?\}?")
# "+..." or "-\,..." opens a block that continues the previous one; "-147-20" is just a negative number
LEADING_OP = re.compile(r"^(?:\s|~)*(?:\+|\\cdot|\\times|\\pm|\\mp|[-−–]\s*\\[,;:! ])")
PERCENT = re.compile(r"\\%|%")
DECIMAL = re.compile(r"\d+\.\d+")


def _braced(s: str, i: int) -> tuple[str | None, int]:
    """The {...} group starting at s[i] == '{': (content, index after it), or (None, i)."""
    if i >= len(s) or s[i] != "{":
        return None, i
    depth, j = 0, i
    while j < len(s):
        depth += {"{": 1, "}": -1}.get(s[j], 0)
        if depth == 0:
            return s[i + 1 : j], j + 1
        j += 1
    return None, i


def _latex(s: str) -> str:
    """\\frac, \\sqrt and ^{...} as Python; ValueError when a group does not close."""
    out, i = "", 0
    while i < len(s):
        m = re.match(r"\\[dt]?frac", s[i:])
        if m:
            a, j = _braced(s, i + m.end())
            b, k = _braced(s, j)
            if a is None or b is None:
                raise ValueError("frac")
            out += f"(({_latex(a)})/({_latex(b)}))"
            i = k
            continue
        m = re.match(r"\\sqrt(?:\[(\d+)\])?", s[i:])
        if m:
            a, j = _braced(s, i + m.end())
            if a is None:
                raise ValueError("sqrt")
            root = m.group(1)
            out += f"(({_latex(a)})**(1/{root}))" if root else f"sqrt({_latex(a)})"
            i = j
            continue
        if s[i] == "^":
            a, j = _braced(s, i + 1)
            if a is not None:
                if re.search(
                    r"\d(?:\{,\}|[.,])\d", a
                ):  # a rounded exponent (10^{60{,}206}) is an estimate
                    raise ValueError("rounded exponent")
                out += f"**({_latex(a)})"
                i = j
                continue
            out += "**"
            i += 1
            continue
        out += s[i]
        i += 1
    return out


def unit(side: str) -> str:
    """The unit written at the end of a side ("\\text{nm}"), normalised, or ""."""
    m = UNIT.search(side.strip())
    return re.sub(r"\s|\\", "", m.group(1)) if m else ""


def expression(side: str, percent: bool = True) -> str | None:
    """The side as a Python expression of numbers only, or None when it holds anything else."""
    s = side.strip()
    if not s or SKIP_BLOCK.search(s) or "*" in s:  # "a*b": an operation the task defines
        return None
    u = UNIT.search(s)
    if u:
        if "%" in u.group(1):  # "80\text{ \%}"
            s = s[: u.start()] + "\\%"
        else:
            s = s[: u.start()]
    s = re.sub(r"\\left|\\right|\\[,;:! ]|~|\\displaystyle", " ", s)
    s = s.replace("{,}", ".").replace("−", "-").replace("–", "-")
    if re.search(r"\(\s*-?\d+\s*,\s*-?\d+", s):  # (1,2): coordinates or an index pair
        return None
    s = re.sub(r"(?<=\d),(?=\d)", ".", s)  # Uzbek decimal comma: 2,5
    s = BASED.sub(
        lambda m: (
            str(int(m.group(1), int(m.group(2))))
            if _digits_ok(m.group(1), int(m.group(2)))
            else "X"
        ),
        s,
    )
    s = re.sub(r"\\cdot|\\times|·|×|\\ast", "*", s)
    s = PERCENT.sub("*0.01" if percent else "", s)
    s = s.replace("\\pi", "(pi)").replace("π", "(pi)")
    if s.count(":") == 1:  # 600:3 is a division; 9:3:3:1 is a ratio
        s = s.replace(":", "/")
    try:
        s = _latex(s)
    except ValueError:
        return None
    s = s.replace("{", "(").replace("}", ")").replace("[", "(").replace("]", ")")
    bare = s.replace("sqrt", "").replace("pi", "")
    if re.search(r"[A-Za-z\\_:'\"=<>!&|,]", bare) or not re.search(r"\d", bare):
        return None
    if re.search(r"\d\s*\(|\)\s*[\d(]", s):  # implicit product 2(3): not read
        return None
    return s


def evaluate(expr: str) -> float | None:
    try:
        v: Any = eval(expr, {"__builtins__": {}}, {"sqrt": math.sqrt, "pi": math.pi})  # noqa: S307 - digits and operators only
    except Exception:
        return None
    return (
        float(v)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
        else None
    )


def value(side: str, percent: bool = True) -> float | None:
    """The number a side stands for, or None."""
    expr = expression(side, percent)
    return None if expr is None else evaluate(expr)


def _digits_ok(digits: str, base: int) -> bool:
    return all(int(c, 16) < base for c in digits)


def _spread(expr: str) -> float:
    """How far the result can move when every decimal written in it is only rounded (half a unit each)."""
    base = evaluate(expr)
    total = 0.0
    for m in DECIMAL.finditer(expr):
        d = len(m.group().split(".")[1])
        if d < 2 or len(m.group().replace(".", "").lstrip("0")) < 4:
            continue  # 0.6, 0.15: exact as given; 37.69, 2.083: a rounded result
        hi = evaluate(expr[: m.start()] + repr(float(m.group()) + 0.5 * 10**-d) + expr[m.end() :])
        if hi is not None and base is not None:
            total += abs(hi - base)
    return total


def _shown(expr: str) -> int | None:
    """Decimal places of a side that is one written number, else None."""
    return (
        (len(expr.split(".")[1]) if "." in expr else 0)
        if re.fullmatch(r"\s*-?\d+(?:\.\d+)?\s*", expr)
        else None
    )


def _written(shown: int | None, side: str) -> int | None:
    """Decimal places of a side that is one written number, with or without a percent sign."""
    if shown is not None:
        return shown
    if BASED.search(side) or not PERCENT.search(side):
        return None
    bare = expression(side, percent=False)
    return _shown(bare) if bare is not None else None


def check(message: str) -> list[str]:
    """Problems found: one text per equality whose number sides disagree; empty when all agree."""
    problems: list[str] = []
    for f in formulas(message):
        if SKIP_BLOCK.search(f):
            continue
        for statement in SEPARATORS.split(f):
            sides = statement.split("=")
            for k in range(len(sides) - 1):
                left, right = sides[k], sides[k + 1]
                if k == 0 and LEADING_OP.match(left):  # continues the previous block
                    continue
                if unit(left) and unit(right) and unit(left) != unit(right):
                    continue
                if _unit_definition(left, right) or _unit_definition(right, left):
                    continue
                pct = [bool(PERCENT.search(s)) for s in (left, right)]
                # a percent sign on one side only is either a label ("20+2=22\%") or a conversion
                # ("80:160=50\%"): the equality stands if either reading holds
                readings = [True] if pct[0] == pct[1] else [False, True]
                if _degrees_hold(left, right):
                    continue
                verdicts = [
                    _compare(left, right, keep, pct, alone=len(sides) == 2) for keep in readings
                ]
                if None in verdicts or not all(verdicts):
                    continue
                problems.append(str(verdicts[0]))
    return problems


def _unit_definition(side: str, other: str) -> bool:
    """True for "1 unit = number" with the other unit outside the formula: "$1\\ \\text{MeV}=1{,}6\\cdot10^{-13}$ J"
    is a conversion, not an equality of numbers (false alarm shown in fizika_masalayechim 108057, 2026-12-08)."""
    return bool(unit(side)) and not unit(other) and value(side) == 1.0


DEGREE = {"°", "circ"}  # unit() drops the backslash of \circ


def _degrees_hold(left: str, right: str) -> bool:
    """True when only one side is in degrees and the pair agrees once those degrees are read as radians:
    "\\frac{\\pi}{9} = 20°" was reported as 0.349 ≠ 20 on a right answer (Milliy_Sertifikat_BMBA 1015531,
    2026-11-11). Degrees on both sides ("180°-60°-50°=70°") need no conversion and are compared as before."""
    deg = [unit(s) in DEGREE for s in (left, right)]
    if deg[0] == deg[1]:
        return False
    conv = [
        UNIT.sub("", s.strip()).rstrip("^ ") + "\\cdot\\frac{\\pi}{180}" if d else s
        for s, d in zip((left, right), deg, strict=True)
    ]
    a, b = value(conv[0]), value(conv[1])
    if a is None or b is None:
        return False
    shown = _shown(expression(UNIT.sub("", (left if deg[0] else right).strip()).rstrip("^ ")) or "")
    tol = (0.5 * 10**-shown * math.pi / 180 if shown is not None else 0.0) + 1e-9 * max(
        1.0, abs(a), abs(b)
    )
    return abs(a - b) <= tol * 1.0001


def _compare(
    left: str, right: str, keep: bool, pct: list[bool], alone: bool = True
) -> bool | str | None:
    """None when the pair cannot be read, False when it holds, else the problem text."""
    ea, eb = expression(left, keep), expression(right, keep)
    if ea is None or eb is None:
        return None
    sa = None if BASED.search(left) else _shown(ea)  # 1011_2 is a conversion, not a bare number
    sb = None if BASED.search(right) else _shown(eb)
    if alone and sa is not None and sb is not None:  # a lone "0=2" states a contradiction
        return None
    a, b = evaluate(ea), evaluate(eb)
    if a is None or b is None:
        return None
    # the precision a side was written with: "3{,}6\%" read as 3.6*0.01 is still one decimal, scaled
    # below; without this, a rounded percentage (1,969/54,406 = 3,6%) was reported as wrong (2026-11-10)
    shown = [
        d for d in (_written(s, side) for s, side in ((sa, left), (sb, right))) if d is not None
    ]
    scale = 0.01 if keep and any(pct) else 1.0
    tol = (0.5 * 10 ** -min(shown) * scale if shown else 0.0) + _spread(ea) + _spread(eb)
    tol += 1e-9 * max(1.0, abs(a), abs(b))
    if abs(a - b) <= tol * 1.0001:
        return False
    return f"{left.strip()[:40]} = {right.strip()[:40]}: {a:g} ≠ {b:g}"


def formulas(message: str) -> list[str]:
    """$$display$$ and $inline$ formulas of a reply."""
    blocks = re.findall(r"\$\$(.+?)\$\$", message, re.S)
    inline = re.findall(
        r"(?<!\$)\$(?!\$)([^$\n]+?)\$(?!\$)", re.sub(r"\$\$.+?\$\$", "", message, flags=re.S)
    )
    return blocks + inline
