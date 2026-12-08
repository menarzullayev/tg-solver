"""Reply language and script: detect what the person wrote, say what the reply must be, check that it is.

Pure functions, no I/O, no model, no clock. Ported and tightened from the Oliy Matematika TV bot
(aisolver/router.py detect_script / lint_language, aisolver/product.py lang_fix flow); the differences are
deliberate: unknown is a real answer (short or formula-only texts), single Latin letters are variables and
not evidence, and English askers keep their own language instead of being silently mapped to Uzbek.

Languages: "uz-latn", "uz-cyrl", "ru", "en", plus "cyrl" = "Cyrillic script, language unclear" (Cyrillic text
that carries no sign of being Russian or Uzbek). A reply is checked by script first, then by the letters
and word lists that separate Uzbek Cyrillic (ў қ ғ ҳ) from Russian (ы щ ь).

Group config `languages` (config.json) values: "uz" / "auto" / missing = follow the person; "ru",
"uz-latn", "uz-cyrl", "en" = fixed for that group (overrides the person, as the Alg_Matan decision of 2026-11-05).
"""

import re
import threading
from collections.abc import Iterable
from typing import NamedTuple

LANGUAGES = ("uz-latn", "uz-cyrl", "ru", "en")
EXPECTED = (*LANGUAGES, "cyrl")
UNKNOWN = "unknown"
AUTO = ("", "uz", "auto", "person", None)

MIN_LETTERS = 8  # fewer prose letters than this: no verdict (unknown)
MIN_LINT_LETTERS = 15  # a reply with less prose than this is not judged
MIN_CONFIDENCE = 0.6  # below this a detection is not used as an expectation
CYR_SHARE_MIN = 0.6  # Cyrillic share of a Cyrillic reply
CYR_SHARE_MAX_LATN = 0.2  # Cyrillic share allowed in a Latin reply

_CYR = re.compile(r"[Ѐ-ӿ]")
_LAT = re.compile(r"[A-Za-z]")
_WORD = re.compile(r"[^\W\d_]+(?:['‘’ʻʼ`][^\W\d_]+)?", re.U)
_UZ_CYR_LETTERS = set("ўқғҳЎҚҒҲ")
_RU_ONLY_LETTERS = set("ыщьЫЩЬ")
_UZ_CYR_WORDS = {
    "ва",
    "учун",
    "билан",
    "тенглама",
    "тенгламани",
    "ечинг",
    "масала",
    "масалани",
    "топинг",
    "керак",
    "нима",
    "қандай",
    "ёрдам",
    "эмас",
    "ҳам",
    "бу",
    "бўлади",
    "бор",
    "йўқ",
    "жавоб",
    "ечим",
    "мисол",
    "ҳисобланг",
    "кўрсатинг",
    "исботланг",
    "берилган",
    "агар",
    "унда",
    "чунки",
    "лекин",
    "ёзинг",
    "айтинг",
    "тушунтиринг",
}
_RU_WORDS = {
    "и",
    "что",
    "как",
    "найти",
    "найдите",
    "решить",
    "решите",
    "уравнение",
    "уравнения",
    "помогите",
    "задача",
    "задачу",
    "пожалуйста",
    "это",
    "для",
    "если",
    "то",
    "при",
    "по",
    "из",
    "от",
    "на",
    "не",
    "ответ",
    "решение",
    "вычислите",
    "докажите",
    "покажите",
    "объясните",
    "потому",
    "чтобы",
    "где",
    "тогда",
    "значит",
    "является",
    "равно",
}
_UZ_LAT_WORDS = {
    "va",
    "bu",
    "nima",
    "qanday",
    "yechib",
    "yeching",
    "ber",
    "bering",
    "masala",
    "tenglama",
    "hisobla",
    "topish",
    "topin",
    "uchun",
    "bilan",
    "men",
    "siz",
    "salom",
    "rahmat",
    "kerak",
    "iltimos",
    "yordam",
    "xato",
    "tashlang",
    "javob",
    "yechim",
    "misol",
    "tekshir",
    "tushuntir",
    "tushuntiring",
    "aka",
    "opa",
    "nechi",
    "nega",
    "qilib",
    "assalomu",
    "alaykum",
    "hisoblang",
    "toping",
    "isbotlang",
    "ham",
    "emas",
    "bor",
    "yoq",
    "agar",
    "unda",
    "chunki",
    "lekin",
    "yozing",
    "ayting",
    "berilgan",
    "tenglamani",
    "masalani",
    "qiling",
    "qaysi",
    "qancha",
}
_UZ_LAT_SUFFIXES = (
    "ning",
    "lar",
    "dan",
    "miz",
    "siz",
    "moq",
    "ish",
    "ini",
    "ani",
    "lik",
    "gan",
    "yapti",
    "ayotgan",
)
_EN_WORDS = {
    "the",
    "is",
    "are",
    "what",
    "solve",
    "find",
    "please",
    "how",
    "of",
    "and",
    "to",
    "hello",
    "thanks",
    "thank",
    "you",
    "answer",
    "equation",
    "explain",
    "why",
    "can",
    "help",
    "with",
    "this",
    "problem",
    "give",
    "me",
    "for",
    "that",
    "from",
    "have",
    "has",
    "does",
    "show",
    "prove",
    "calculate",
    "compute",
    "value",
    "when",
    "where",
    "which",
    "than",
    "then",
    "there",
    "your",
    "not",
    "was",
    "were",
    "but",
    "its",
    "his",
    "her",
    "who",
    "will",
    "would",
}
_MATH_WORDS = {
    "sin",
    "cos",
    "tan",
    "tg",
    "ctg",
    "cot",
    "log",
    "ln",
    "lg",
    "lim",
    "sqrt",
    "exp",
    "max",
    "min",
    "det",
    "mod",
    "arcsin",
    "arccos",
    "arctan",
    "arctg",
    "sinh",
    "cosh",
    "tanh",
    "rank",
    "sup",
    "inf",
    "const",
    "gcd",
    "lcm",
}

_PROSE_STRIP = [
    re.compile(p, re.S)
    for p in (
        r"```.*?```",
        r"~~~.*?~~~",
        r"\$\$.*?\$\$",
        r"\\\[.*?\\\]",
        r"\\\(.*?\\\)",
        r"(?<!\$)\$(?!\$)[^$\n]+?\$(?!\$)",
        r"`[^`\n]*`",
        r"<[^<>\n]*>",
        r"&[a-z]+;",
        r"https?://\S+",
        r"tg://\S+",
        r"\{\{figure[^}]*\}\}",
        r"@\w+",
        r"\\[A-Za-z]+",
    )
]


class ScriptGuess(NamedTuple):
    lang: str  # "uz-latn" | "uz-cyrl" | "ru" | "en" | "unknown"
    confidence: float  # 0..1, 0 for unknown


class Resolved(NamedTuple):
    lang: str | None  # one of EXPECTED, or None = no expectation
    source: str  # "override" | "detected" | "default" | "none"
    confidence: float


def prose(text: str) -> str:
    """The words a person (or the model) wrote: formulas, code, tags, links, mentions and LaTeX commands removed."""
    t = text or ""
    for rx in _PROSE_STRIP:
        t = rx.sub(" ", t)
    return t


def _norm(w: str) -> str:
    return (
        w.lower()
        .replace("’", "'")
        .replace("‘", "'")
        .replace("ʻ", "'")
        .replace("ʼ", "'")
        .replace("`", "'")
    )


def _latin_words(words: Iterable[str]) -> list[str]:
    return [w for w in words if len(w) >= 2 and _LAT.match(w) and w not in _MATH_WORDS]


def _conf(margin: int, total: int) -> float:
    """Confidence from the evidence margin; capped, never certain."""
    return round(min(0.95, 0.55 + 0.1 * margin + (0.05 if total >= 6 else 0.0)), 2)


def detect_script(text: str) -> ScriptGuess:
    """Language/script of a text without a model. Formulas, code, tags and numbers are ignored.
    Returns ScriptGuess("unknown", 0.0) when there is too little prose or no evidence."""
    t = prose(text)
    words = [_norm(w) for w in _WORD.findall(t)]
    cyr = len(_CYR.findall(t))
    lat_words = _latin_words(words)
    lat = sum(len(w) for w in lat_words)  # single Latin letters are variables, not evidence
    if cyr + lat < MIN_LETTERS:
        return ScriptGuess(UNKNOWN, 0.0)
    if cyr >= lat:
        uz = sum(3 for ch in t if ch in _UZ_CYR_LETTERS) + sum(
            1 for w in words if w in _UZ_CYR_WORDS
        )
        ru = sum(3 for ch in t if ch in _RU_ONLY_LETTERS) + sum(1 for w in words if w in _RU_WORDS)
        if uz == ru:
            return ScriptGuess(
                "ru", 0.5
            )  # Cyrillic, language unclear: callers treat < MIN_CONFIDENCE as "cyrl"
        lang = "uz-cyrl" if uz > ru else "ru"
        return ScriptGuess(lang, _conf(abs(uz - ru), len(words)))
    uz = sum(1 for w in lat_words if w in _UZ_LAT_WORDS) + sum(1 for w in lat_words if "'" in w)
    en = sum(1 for w in lat_words if w in _EN_WORDS)
    if not uz and not en:
        uz += sum(
            1 for w in lat_words if len(w) >= 5 and w.endswith(_UZ_LAT_SUFFIXES)
        )  # weak: only when nothing else is known
        if not uz:
            return ScriptGuess(UNKNOWN, 0.0)
        return ScriptGuess("uz-latn", min(0.6, _conf(uz, len(words))))
    if en > uz:
        return ScriptGuess("en", _conf(en - uz, len(words)))
    if uz > en:
        return ScriptGuess("uz-latn", _conf(uz - en, len(words)))
    return ScriptGuess(UNKNOWN, 0.0)


def resolve_language(
    chat_language: object, message_texts: Iterable[object] = (), default: str | None = None
) -> Resolved:
    """What language must the reply be in. `chat_language` is config.json `languages[chat]` (None/"uz"/"auto" = follow
    the person). `message_texts` are the asker's messages, oldest first; the newest one with a confident reading wins.
    Cyrillic with no sign of Russian or Uzbek gives "cyrl"; nothing readable gives `default` (None = no expectation)."""
    ov = (chat_language or "").strip().lower() if isinstance(chat_language, str) else chat_language
    if ov in AUTO:
        pass
    elif ov in ("uz-lat", "uz_latn", "latn"):
        return Resolved("uz-latn", "override", 1.0)
    elif ov in ("uz-cyr", "uz_cyrl", "uz-cyrillic", "uz_cyr"):
        return Resolved("uz-cyrl", "override", 1.0)
    elif ov in LANGUAGES:
        return Resolved(ov, "override", 1.0)
    # an unknown override value is ignored (follow the person) rather than trusted
    weak = None
    for text in reversed([x for x in (message_texts or ()) if isinstance(x, str)]):
        g = detect_script(text)
        if g.lang == UNKNOWN:
            continue
        if g.confidence >= MIN_CONFIDENCE:
            return Resolved(g.lang, "detected", g.confidence)
        if g.lang == "ru" and weak is None:  # ambiguous Cyrillic
            weak = Resolved("cyrl", "detected", g.confidence)
        elif weak is None:
            weak = Resolved(g.lang, "detected", g.confidence)
    if weak and weak.lang == "cyrl":
        return weak
    if default in EXPECTED:
        return Resolved(default, "default", 0.0)
    return Resolved(None, "none", 0.0)


def expected_language(
    chat_language: object, message_texts: Iterable[object] = (), default: str | None = None
) -> str | None:
    """resolve_language(...).lang: one of EXPECTED, or None when there is nothing to enforce."""
    return resolve_language(chat_language, message_texts, default).lang


# ---------------------------------------------------------------- directive (goes into the USER turn)
_DIRECTIVE = {
    "uz-latn": "Reply language: Uzbek, LATIN script (o', g', sh, ch). Write the whole reply, including the section labels "
    "(**Shart.**, ## Javob), in Uzbek Latin; do not use Cyrillic letters in the prose.",
    "uz-cyrl": "Reply language: Uzbek, CYRILLIC script (ў қ ғ ҳ). Write the whole reply, including the section labels "
    "(**Шарт.**, ## Жавоб), in Cyrillic; do not use Latin letters in the prose.",
    "ru": "Reply language: Russian, Cyrillic script. Write the whole reply, including the section labels "
    "(**Условие.**, ## Ответ), in Russian.",
    "en": "Reply language: English. Write the prose in English; keep the section labels exactly as the format names them "
    "(**Shart.**, ## Javob).",
    "cyrl": "Reply script: CYRILLIC, in the language the person wrote (Uzbek or Russian). Write the whole reply, including the "
    "section labels (**Шарт.** and ## Жавоб, or **Условие.** and ## Ответ), in Cyrillic; do not use Latin letters in the prose.",
}


def language_directive(lang: str | None) -> str:
    """One paragraph for the USER turn (never the system prompt: the cached system prefix stays identical for every
    language). Empty string for no/unknown language. Prepend "\\n\\n" when appending to a user message."""
    return _DIRECTIVE.get(lang or "", "")


# ---------------------------------------------------------------- lint
_HEADER = {"uz-latn": "**Shart", "uz-cyrl": "**Шарт", "ru": "**Условие"}


def _counts(p: str) -> tuple[int, int]:
    words = _WORD.findall(p)
    cyr = len(_CYR.findall(p))
    lat = sum(len(w) for w in _latin_words(_norm(w) for w in words))
    return cyr, lat


def lint_language(reply_markdown: str, expected_lang: str | None) -> list[str]:
    """Deterministic post-check. Returns problems as "code: detail" strings ([] = fine, or nothing to judge).
    Codes: script, header, ru_has_uz_letters, uz_cyrl_vs_ru. Formulas, code, tags, links and numbers are ignored; prose
    shorter than MIN_LINT_LETTERS is not judged (but a wrong section header always is)."""
    lang = expected_lang if expected_lang in EXPECTED else None
    if not lang:
        return []
    text = reply_markdown or ""
    problems: list[str] = []
    wrong = [k for k, h in _HEADER.items() if h in text and lang in _HEADER and k != lang]
    if wrong and lang in _HEADER and _HEADER[lang] not in text:
        problems.append(f"header: section label is for {wrong[0]}, expected {_HEADER[lang]}.")
    p = prose(text)
    cyr, lat = _counts(p)
    if cyr + lat < MIN_LINT_LETTERS:
        return problems
    share = cyr / (cyr + lat)
    pct = round(share * 100)
    if lang in ("uz-cyrl", "ru", "cyrl") and share < CYR_SHARE_MIN:
        problems.append(f"script: reply is {pct}% Cyrillic, expected {lang} (Cyrillic).")
    if lang in ("uz-latn", "en") and share > CYR_SHARE_MAX_LATN:
        problems.append(f"script: reply is {pct}% Cyrillic, expected {lang} (Latin).")
    if lang in ("ru", "uz-cyrl") and share >= CYR_SHARE_MIN:
        g = detect_script(p)
        if lang == "ru" and sum(1 for ch in p if ch in _UZ_CYR_LETTERS) >= 2:
            problems.append(
                "ru_has_uz_letters: Russian reply contains Uzbek Cyrillic letters (ў қ ғ ҳ)."
            )
        elif g.lang in ("ru", "uz-cyrl") and g.lang != lang and g.confidence >= 0.7:
            problems.append(f"uz_cyrl_vs_ru: reply reads as {g.lang}, expected {lang}.")
    return problems


def problem_codes(problems: Iterable[object]) -> list[str]:
    """The stable code of each problem string (the part before the colon), for counters."""
    return [str(x).split(":", 1)[0] for x in problems]


# ---------------------------------------------------------------- one-shot rewrite (Sonnet, no tools)
LANG_FIX_SYSTEM = (
    "Rewrite a Telegram message in the language and script required below. Change ONLY the language and script of the prose "
    "and the section labels; never change any number, sign, formula, step or the final answer. Keep the layout and every "
    "Markdown/LaTeX construct, table, <details> block and {{figure}} mark exactly as they are. Return only the rewritten message."
)
LANG_FIX_SCHEMA = {
    "type": "object",
    "required": ["message"],
    "properties": {"message": {"type": "string"}},
}


def lang_fix_system(lang: str | None) -> str:
    """LANG_FIX_SYSTEM plus the directive of the required language."""
    d = language_directive(lang)
    return LANG_FIX_SYSTEM + ("\n\n" + d if d else "")


def lang_fix_user(problems: Iterable[str], message: str) -> str:
    """User turn of the rewrite call."""
    return "Problems found:\n- " + "\n- ".join(problems) + f"\n\n<message>\n{message}\n</message>"


# ---------------------------------------------------------------- counters
COUNTER_NAMES = (
    "expected_override",
    "expected_detected",
    "expected_none",
    "directive_added",
    "lint_ok",
    "lint_problem",
    "fix_called",
    "fix_ok",
    "fix_failed",
    "unverified",
)


class Counters:
    """Thread-safe in-memory counters for the language gate; the caller decides when to log snapshot()."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._n: dict[str, int] = dict.fromkeys(COUNTER_NAMES, 0)

    def bump(self, name: str, by: int = 1) -> None:
        with self._lock:
            self._n[name] = self._n.get(name, 0) + by

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(self._n)

    def note_resolved(self, r: Resolved) -> None:
        self.bump(
            {"override": "expected_override", "detected": "expected_detected"}.get(
                r.source, "expected_none"
            )
        )
        if r.lang:
            self.bump("lang_" + r.lang.replace("-", "_"))

    def note_lint(self, problems: Iterable[object]) -> None:
        self.bump("lint_problem" if problems else "lint_ok")
        for c in problem_codes(problems):
            self.bump("problem_" + c)

    def line(self) -> str:
        """One log line: only non-zero counters, e.g. 'langcheck lint_ok=12 lint_problem=1 fix_ok=1'."""
        s = self.snapshot()
        return "langcheck " + " ".join(f"{k}={v}" for k, v in sorted(s.items()) if v)
