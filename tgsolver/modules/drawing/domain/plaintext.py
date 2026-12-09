"""Decorative "font" text (letters borrowed from other scripts) back to plain letters.

Case Kimyo_masala_yech1m 283380 (2026-11-08): a chemistry task typed with a font generator
("ოꪱᜒડ ડυᥣ𝖿ɑ𝗍" for "mis sulfat") was read by triage as an advertisement and skipped.
"""

import re
import unicodedata
from typing import Any

# letters that only ever appear here as decoration: their presence switches on the full fold
DECOR = {
    "ꪱᜒ": "i",
    "ꪱ": "i",
    "ᜒ": "",
    "𐓣": "n",
    "ᥣ": "l",
    "ო": "m",
    "ડ": "s",
    "౿": "e",
    "ᑯ": "d",
    "ᑲ": "b",
    "ƙ": "k",
    "ʑ": "z",
    "ɕ": "c",
}
# lookalikes that are also real symbols (ρ is density, υ a velocity): folded only in decorated text
LOOKALIKE = {"ɑ": "a", "υ": "u", "ρ": "p", "ɣ": "y", "ɡ": "g"}
MATH_ALNUM = re.compile("[\U0001d400-\U0001d7ff]")
_DECOR = re.compile("|".join(sorted(map(re.escape, DECOR), key=len, reverse=True)))


def plain(text: Any) -> Any:
    """The text in plain letters; ordinary Latin, Cyrillic and Greek text comes back unchanged."""
    if not text:
        return text
    text = MATH_ALNUM.sub(lambda m: unicodedata.normalize("NFKC", m.group()), text)
    if not _DECOR.search(text):
        return text
    text = _DECOR.sub(lambda m: DECOR[m.group()], text)
    return "".join(LOOKALIKE.get(c, c) for c in text)


TAGS = re.compile(
    r"==(?P<result>.+?)==|(?<![\w+])\+\+(?=\S)(?P<formula>.+?)(?<=\S)\+\+(?![\w+])"
    r"|(?<![\w!])!!(?=\S)(?P<warning>.+?)(?<=\S)!!(?![\w!])"
)


def strip_tags(text: Any) -> Any:
    """The reply text without the notebook tags: "==" and "++" would show as they are."""
    return TAGS.sub(lambda m: m.group("result") or m.group("formula") or m.group("warning"), text)
