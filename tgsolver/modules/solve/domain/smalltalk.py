"""Small talk: messages that need no solving (moved from service.py, 0007 L3 PR A)."""

import re
from typing import Any

# Only words that cannot carry a request: a wider keyword filter was measured on 97 real requests
# and lost 6 of them (a Cyrillic greeting), so anything unknown still goes to triage.
SMALL_TALK = frozenset(
    [
        "rahmat",
        "raxmat",
        "kattakon",
        "katta",
        "tashakkur",
        "spasibo",
        "ha",
        "xa",
        "yoq",
        "yo'q",
        # Uzbek turned comma (U+02BB) and Cyrillic letters, written as escapes
        "yo\u02bbq",
        "ok",
        "okay",
        "oke",
        "mayli",
        "xop",
        "xo'p",
        "assalomu",
        "assalom",
        "alaykum",
        "aleykum",
        "salom",
        "hammaga",
        "barchaga",
        "va",
        "valaykum",
        "vaalaykum",
        "tushundim",
        # Uzbek turned comma (U+02BB) and Cyrillic letters, written as escapes
        "tushunarli",
        "buldi",
        "boldi",
        "bo'ldi",
        "bo\u02bbldi",
        "aka",
        "opa",
        "ustoz",
        "sizi",
        # Uzbek turned comma (U+02BB) and Cyrillic letters, written as escapes
        "sizga",
        "ham",
        "juda",
        "ko'p",
        "kop",
        "ko\u02bbp",
        "\u0440\u0430\u0445\u043c\u0430\u0442",
        # Uzbek turned comma (U+02BB) and Cyrillic letters, written as escapes
        "\u043a\u0430\u0442\u0442\u0430",
        "\u043a\u0430\u0442\u0430\u043a\u043e\u043d",
        # Uzbek turned comma (U+02BB) and Cyrillic letters, written as escapes
        "\u0445\u0430",
        "\u0439\u0443\u043a",
        "\u043e\u043a",
        "\u043c\u0430\u0439\u043b\u0438",
        # Uzbek turned comma (U+02BB) and Cyrillic letters, written as escapes
        "\u0445\u043e\u043f",
        "\u0430\u0441\u0441\u0430\u043b\u043e\u043c\u0443",
        # Uzbek turned comma (U+02BB) and Cyrillic letters, written as escapes
        "\u0430\u043b\u0430\u0439\u043a\u0443\u043c",
        "\u0441\u0430\u043b\u043e\u043c",
        # Uzbek turned comma (U+02BB) and Cyrillic letters, written as escapes
        "\u0430\u043a\u0430",
        "\u043e\u043f\u0430",
        "\u0443\u0441\u0442\u043e\u0437",
        # Uzbek turned comma (U+02BB) and Cyrillic letters, written as escapes
        "\u0436\u0443\u0434\u0430",
        "\u043a\u0443\u043f",
        # Uzbek turned comma (U+02BB) and Cyrillic letters, written as escapes
        "\u0441\u043f\u0430\u0441\u0438\u0431\u043e",
        "\u0431\u043e\u043b\u044c\u0448\u043e\u0435",
        # Uzbek turned comma (U+02BB) and Cyrillic letters, written as escapes
        "\u0434\u0430",
        "\u043d\u0435\u0442",
        "\u043f\u0440\u0438\u0432\u0435\u0442",
        # Uzbek turned comma (U+02BB) and Cyrillic letters, written as escapes
        "\u0437\u0434\u0440\u0430\u0432\u0441\u0442\u0432\u0443\u0439\u0442\u0435",
        # Uzbek turned comma (U+02BB) and Cyrillic letters, written as escapes
        "\u0445\u043e\u0440\u043e\u0448\u043e",
        "\u043f\u043e\u043d\u044f\u043b",
        # Uzbek turned comma (U+02BB) and Cyrillic letters, written as escapes
        "\u043f\u043e\u043d\u044f\u043b\u0430",
        "\u043f\u043e\u043d\u044f\u0442\u043d\u043e",
    ]
)


# Uzbek turned comma (U+02BB) and right single quote (U+2019) inside the word pattern, as escapes
WORD = re.compile(r"[^\W\d_]+(?:['\u02bb\u2019`][^\W\d_]+)?")


def is_small_talk(text: Any, media: Any = None) -> Any:
    """A greeting or thanks with nothing to solve; digits, a question mark or any media keep it
    for triage."""
    text = text or ""
    if media or "?" in text or re.search(r"\d", text):
        return False
    return all(w in SMALL_TALK for w in WORD.findall(text.lower().replace("[empty]", "")))
