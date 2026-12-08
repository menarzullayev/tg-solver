"""Biology checks a program can do for certain (owner decision of 2026-11-10).

Chargaff's rule for double-stranded DNA: A = T and G = C, so the four shares add up to 100%.
A reply paragraph about DNK that gives both shares of a pair must give equal ones. Paragraphs
about one strand (zanjir) or about RNA are left alone: there the rule does not hold. The
arithmetic of genetics and molecular-biology answers is checked by tgsolver.arith like any other.
"""

import re

DNA = re.compile(r"\bDNK\b|\bДНК\b|\bDNA\b", re.I)
NOT_DOUBLE = re.compile(r"zanjir|занжир|strand|\bi-?RNK\b|\bm-?RNK\b|\bRNK\b|\bРНК\b|\bRNA\b", re.I)
SHARE = re.compile(
    r"(?<![A-Za-z\\])([ATGCS]|Ts)\s*(?:=|—|-|:)\s*(\d+(?:[.,]\d+)?|\d+\{,\}\d+)\s*\\?%"
)


def shares(paragraph: str) -> dict[str, float]:
    """{"A": 20.0, ...} from "A = 20%" style statements; C and S (sitozin) and Ts are one base."""
    out: dict[str, float] = {}
    for base, num in SHARE.findall(paragraph):
        base = {"S": "C", "Ts": "C"}.get(base, base)
        out.setdefault(base, float(num.replace("{,}", ".").replace(",", ".")))
    return out


def check(message: str) -> list[str]:
    problems: list[str] = []
    for para in re.split(r"\n\s*\n", message):
        if not DNA.search(para) or NOT_DOUBLE.search(para):
            continue
        s = shares(para)
        for x, y in (("A", "T"), ("G", "C")):
            if x in s and y in s and abs(s[x] - s[y]) > 0.05:
                problems.append(
                    f"DNK: {x} = {s[x]:g}%, {y} = {s[y]:g}% (Chargaff: teng bo'lishi kerak)"
                )
        if len(s) == 4 and abs(sum(s.values()) - 100) > 0.1:
            problems.append(f"DNK: A+T+G+C = {sum(s.values()):g}% (100% bo'lishi kerak)")
    return problems
