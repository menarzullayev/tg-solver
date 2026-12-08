"""Code checks for chemistry answers (decision of 2026-11-05): a model can miss a wrong coefficient,
arithmetic cannot. Every reaction written with \\mathrm{...} must balance in atoms and charge, and
every M(formula)=value must match the formula. What cannot be parsed is skipped, never failed:
a schematic chain or a generic R-COOH says nothing about the answer being wrong.
"""

import re
from collections import Counter
from collections.abc import Mapping
from fractions import Fraction
from typing import Any

MASS = {
    "H": 1.008,
    "He": 4.003,
    "Li": 6.94,
    "Be": 9.012,
    "B": 10.81,
    "C": 12.011,
    "N": 14.007,
    "O": 15.999,
    "F": 18.998,
    "Ne": 20.18,
    "Na": 22.99,
    "Mg": 24.305,
    "Al": 26.982,
    "Si": 28.085,
    "P": 30.974,
    "S": 32.06,
    "Cl": 35.45,
    "Ar": 39.95,
    "K": 39.098,
    "Ca": 40.078,
    "Sc": 44.956,
    "Ti": 47.867,
    "V": 50.942,
    "Cr": 51.996,
    "Mn": 54.938,
    "Fe": 55.845,
    "Co": 58.933,
    "Ni": 58.693,
    "Cu": 63.546,
    "Zn": 65.38,
    "Ga": 69.723,
    "Ge": 72.63,
    "As": 74.922,
    "Se": 78.971,
    "Br": 79.904,
    "Kr": 83.798,
    "Rb": 85.468,
    "Sr": 87.62,
    "Y": 88.906,
    "Zr": 91.224,
    "Nb": 92.906,
    "Mo": 95.95,
    "Ag": 107.868,
    "Cd": 112.414,
    "In": 114.818,
    "Sn": 118.71,
    "Sb": 121.76,
    "Te": 127.6,
    "I": 126.904,
    "Xe": 131.293,
    "Cs": 132.905,
    "Ba": 137.327,
    "La": 138.905,
    "Ce": 140.116,
    "W": 183.84,
    "Pt": 195.084,
    "Au": 196.967,
    "Hg": 200.592,
    "Tl": 204.38,
    "Pb": 207.2,
    "Bi": 208.98,
    "Ra": 226.0,
    "U": 238.029,
    "Th": 232.038,
    "Pd": 106.42,
    "Ru": 101.07,
    "Rh": 102.906,
    "Os": 190.23,
    "Ir": 192.217,
}
ARROW = re.compile(r"\\(?:long)?(?:rightarrow|rightleftharpoons|to)(?![a-zA-Z])|→|⇌|⟶")
MOLAR_TOLERANCE = 0.6
BOOK_MASS = {k: round(v) for k, v in MASS.items()} | {
    "Cl": 35.5
}  # school books: Cu 64, S 32, Cl 35.5


class UnparsedError(ValueError):
    pass


def _clean(tex: str) -> str:
    t = ARROW.sub("→", tex)  # before the spaces go: \rightarrow H would become one word
    t = re.sub(r"\\(?:left|right)(?=[(\[\]).])", "", t)
    while True:
        new = re.sub(r"\\(?:mathrm|text|rm)\s*\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}", r"\1", t)
        if new == t:
            break
        t = new
    t = re.sub(r"\\[,;:! ]|\\quad|\\qquad|\\(?:down|up)arrow|↓|↑|~", "", t)
    t = t.replace("\\cdot", "·").replace("−", "-").replace("–", "-")
    t = re.sub(r"\((?:g|s|l|aq|q|r|k|e)\)", "", t)  # state labels
    return re.sub(r"\s+", "", t)


def _charge(text: str) -> int:
    """'2-' , '+' , '3+' -> a number."""
    m = re.fullmatch(r"(\d*)([+-])|([+-])(\d+)", text)
    if not m:
        raise UnparsedError(text)
    num, sign = (m.group(1), m.group(2)) if m.group(2) else (m.group(4), m.group(3))
    return int(num or 1) * (1 if sign == "+" else -1)


def _species(text: str) -> tuple[Counter[str], Fraction]:
    """Atoms and charge of one formula, coefficient included: returns (Counter, charge)."""
    coef = Fraction(1)
    m = re.match(r"\\d?t?frac\{(\d+)\}\{(\d+)\}", text)
    if m:
        coef, text = Fraction(int(m.group(1)), int(m.group(2))), text[m.end() :]
    else:
        m = re.match(r"\d+(?:[.,]\d+)?", text)
        if m:
            coef, text = Fraction(m.group(0).replace(",", ".")), text[m.end() :]
    if not text:
        raise UnparsedError("empty")
    if re.fullmatch(r"e(?:\^\{?-\}?)?", text):
        return Counter(), -coef
    atoms: dict[str, Fraction] = {}
    charge: Fraction = Fraction(0)
    for part_no, part in enumerate(text.split("·")):
        mult = Fraction(1)
        if part_no:  # the water of a hydrate: CuSO4·5H2O
            m = re.match(r"\d+", part)
            if m:
                mult, part = Fraction(int(m.group(0))), part[m.end() :]
        a, ch = _formula(part)
        for k, v in a.items():
            atoms[k] = atoms.get(k, Fraction(0)) + v * mult
        charge += ch * mult
    return Counter({k: v * coef for k, v in atoms.items()}), charge * coef


def _formula(text: str) -> tuple[Counter[str], Any]:
    stack: list[Counter[str]] = [Counter()]
    i, charge = 0, 0
    while i < len(text):
        ch = text[i]
        if ch in "([":
            stack.append(Counter())
            i += 1
        elif ch in ")]":
            if len(stack) == 1:
                raise UnparsedError(text)
            group = stack.pop()
            i += 1
            n, i = _count(text, i)
            for k, v in group.items():
                stack[-1][k] += v * n
        elif ch == "^":
            m = re.compile(r"\^\{([^{}]*)\}|\^([+-])").match(text, i)
            if not m or i + len(m.group(0)) != len(text):
                raise UnparsedError(text)
            charge = _charge(m.group(1) or m.group(2))
            i = len(text)
        else:
            m = re.compile(r"[A-Z][a-z]?").match(text, i)
            if not m or m.group(0) not in MASS:
                raise UnparsedError(text)
            i = m.end()
            n, i = _count(text, i)
            stack[-1][m.group(0)] += n
    if len(stack) != 1 or not stack[0]:
        raise UnparsedError(text)
    return stack[0], charge


def _count(text: str, i: int) -> tuple[int, int]:
    m = re.compile(r"_\{(\d+)\}|_(\d)|(\d+)").match(text, i)
    if not m:
        return 1, i
    return int(m.group(1) or m.group(2) or m.group(3)), m.end()


def _side(text: str) -> list[str]:
    """Split at + signs that are not a charge."""
    parts: list[str] = []
    cur, depth, i = "", 0, 0
    while i < len(text):
        c = text[i]
        if c == "^":
            m = re.compile(r"\^\{[^{}]*\}|\^[+-]").match(text, i)
            if not m:
                raise UnparsedError(text)
            cur += m.group(0)
            i = m.end()
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        if c == "+" and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += c
        i += 1
    parts.append(cur)
    if not all(parts):
        raise UnparsedError(text)
    return parts


OX_STATE = re.compile(r"([A-Z][a-z]?)\^\{?[+-]\d*\}?")


def balance_problem(tex: str) -> str | None:
    """None when the reaction balances or cannot be read; otherwise what does not balance."""
    pieces = ARROW.split(_clean(tex))
    if len(pieces) != 2:
        return None
    try:
        sides: list[tuple[Counter[str], Any]] = []
        for piece in pieces:
            atoms: Counter[str] = Counter()
            charge: Fraction = Fraction(0)
            for sp in _side(piece):
                a, ch = _species(sp)
                atoms.update(a)
                charge += ch
            sides.append((atoms, charge))
    except UnparsedError, ValueError, ZeroDivisionError:
        return None
    # "S^{-2} -> S^{+6}" (sign before the digit) is an oxidation-state change, not a reaction
    # (Kimyo_Sertifikat_Chat 785030); an ion charge "Fe^{3+}" (digit first) is still checked
    states = [OX_STATE.fullmatch(p.strip()) for p in pieces]
    first, second = states[0], states[1]
    if first and second and first.group(1) == second.group(1):
        return None
    (la, lc), (ra, rc) = sides
    diff = {k: la[k] - ra[k] for k in set(la) | set(ra) if la[k] != ra[k]}
    if diff:
        return (
            "atomlar teng emas ("
            + ", ".join(f"{k}: {la[k]} va {ra[k]}" for k in sorted(diff))
            + ")"
        )
    if lc != rc:
        return f"zaryad teng emas ({lc} va {rc})"
    return None


def molar_mass(formula: str, table: Mapping[str, float] = MASS) -> float:
    atoms, _ = _species(_clean(formula))
    return sum(table[k] * float(v) for k, v in atoms.items())


def _formulas(text: str) -> tuple[list[str], list[str]]:
    blocks = re.findall(r"\$\$(.+?)\$\$", text, re.S)
    inline = re.findall(
        r"(?<!\$)\$(?!\$)([^$\n]+?)\$(?!\$)", re.sub(r"\$\$.+?\$\$", "", text, flags=re.S)
    )
    return blocks, inline


def _reactions(blocks: list[str]) -> list[str]:
    """Reactions, joining one that is broken over consecutive display blocks to fit a phone."""
    out: list[str] = []
    cur = ""
    for raw in blocks:
        b = raw.strip()
        if cur and re.match(
            r"(\+|\\(?:long)?(?:rightarrow|rightleftharpoons|to)(?![a-zA-Z])|→|⇌)", b
        ):
            cur += b
        else:
            if cur:
                out.append(cur)
            cur = b
    if cur:
        out.append(cur)
    # a block ending in an arrow or a plus continues in the next one
    joined: list[str] = []
    i = 0
    while i < len(out):
        cur = out[i]
        while re.search(
            r"(\+|\\(?:long)?(?:rightarrow|rightleftharpoons|to)|→|⇌)\s*$", cur
        ) and i + 1 < len(out):
            i += 1
            cur += out[i]
        joined.append(cur)
        i += 1
    return joined


def unknowns(message: str) -> set[str]:
    """Single letters the reply uses as names of unknown substances ("X va Y", "Y ning molyar massasi"),
    which must not be read as the elements Y (yttrium), B (boron) and so on."""
    plain = re.sub(r"\$\$.*?\$\$|\$[^$]*\$", " ", message, flags=re.S)
    found = set(
        re.findall(
            r"(?<![\w\\])([A-Z])(?=\s+(?:va|ni|ning|ga|da|dan|metall|modda|element|deb)\b|\s*[=–—])",
            plain,
        )
    )
    found |= set(re.findall(r"\bva\s+([A-Z])\b", plain))
    return found


STATEMENT = re.compile(r"\*\*(?:Shart|Шарт|Условие)\.\*\*")
BALANCE_ASKED = re.compile(
    r"tenglashtir|tenglang|коэффициент|уравняйте|расставьте|тенглаштир", re.I
)


def without_statement(message: str) -> str:
    """The reply minus its **Shart.** section: that is the person's task as written, and a scheme the task
    asks to balance ("tenglamani tenglashtiring") is unbalanced on purpose (Kimyo_Sertifikat_Chat 785030).
    The section ends at the next bold heading or ## heading; without one, at the end of its paragraph."""
    m = STATEMENT.search(message)
    if not m:
        return message
    end = re.compile(r"\n\s*(?:\*\*|#)").search(message, m.end())
    if not end:
        end = re.compile(r"\n\s*\n").search(message, m.end())
    stop = end.start() if end else len(message)
    # only a task that asks for balancing carries an unbalanced scheme; any other statement is checked,
    # so a reply's own reaction written right under **Shart.** is never skipped
    if not BALANCE_ASKED.search(message[m.end() : stop]):
        return message
    return message[: m.start()] + message[stop:]


def check(message: str) -> list[str]:
    """Problems found in a reply; empty when everything readable is right."""
    blocks, inline = _formulas(without_statement(message))
    unknown = unknowns(message)
    problems: list[str] = []
    for tex in _reactions(blocks) + inline:
        if "\\mathrm" not in tex or "\\lim" in tex or not ARROW.search(tex):
            continue  # \mathrm marks chemistry; x\to 0 is mathematics
        # a mole ratio written as "1\ \mathrm{CO_2}\rightarrow1\ \mathrm{Ca(HCO_3)_2}" is no equation: a coefficient
        # followed by an escaped space on both sides (kimyodan_masalalar_guruh 2643749, 2026-11-20)
        arrow = ARROW.search(tex)
        if (
            arrow is not None
            and re.match(r"\s*\d+\\\s", tex[: arrow.start()])
            and re.match(r"\s*\d+\\\s", tex[arrow.end() :])
        ):
            continue
        p = balance_problem(tex)
        if p:
            problems.append(f"{_clean(tex)[:60]}: {p}")
    # not C_M(...): a concentration "C_M(AgNO_3)=0,5" is no molar mass (KIMYO_S_A 951531)
    for m in re.finditer(r"(?<![\w\\])M(?:_r)?\s*\(", "\n".join(blocks + inline)):
        src = "\n".join(blocks + inline)
        depth, i = 1, m.end()
        while i < len(src) and depth:
            depth += {"(": 1, ")": -1}.get(src[i], 0)
            i += 1
        formula = src[m.end() : i - 1]
        value = re.match(r"\s*=\s*(\d+(?:(?:[.,]|\{,\})\d+)?)", src[i:])
        if not value:
            continue
        number = value.group(1)
        # "M(Ba(NO_3)_2) = 137 + 2\cdot14 + 6\cdot16 = 261": the first number is a term, the molar mass is the value
        # after the last "=" of the chain; a sum that never reaches one is not judged (2026-11-20, Kimyo_masala_yech1m
        # 283652: three right molar masses read as 137, 40 and 3 stopped a right answer with a warning)
        if re.match(r"\s*(?:[+\-−×*/]|\\cdot|\\times)", src[i + value.end() :]):
            chain = re.split(r"[$\n;]", src[i : i + 160])[0]
            parts = chain.split("=")
            last = parts[-1] if len(parts) > 2 else ""
            tail = re.match(
                r"\s*(\d+(?:(?:[.,]|\{,\})\d+)?)\s*(?![\d+\-−×*/.,]|\\cdot|\\times)", last
            )
            if not tail:
                continue
            number = tail.group(1)
        got = float(number.replace("{,}", ".").replace(",", "."))
        if _clean(formula).strip() in unknown:  # "M(Y)" of an unknown metal Y, not yttrium
            continue
        try:
            real = molar_mass(formula)
            book = molar_mass(formula, BOOK_MASS)
        except UnparsedError, ValueError:
            continue
        if (
            min(abs(real - got), abs(book - got)) > MOLAR_TOLERANCE
        ):  # either the exact or the school value
            problems.append(f"M({_clean(formula)})={got:g}, aslida {real:.1f}")
    return problems
