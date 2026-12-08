"""The note closing every posted answer (owner decision of 2026-11-08).

About one answer in seven drew "which app is this? is it AI? ChatGPT?" replies. The owner chose to say
it plainly at the end of each solution, in groups and in private chats, instead of answering each time.
The wording is the owner's choice; it is added by code, so it never varies and is never left out.
"""

import re
from typing import Any

# DECISION-014 (owner, 2026-11-23): ONE short line everywhere (pages, captions, rich messages): the long closing quote with
# "mustaqil tekshiruvdan o'tkazildi" is gone. NOTES (the closing quote) and FOOTER_NOTES (the page footer) are the same text.
NOTES = {
    "uz": "AI (Claude) yordamida tayyorlandi · xato topsangiz, javob ostida yozing",
    "uz_cyr": "AI (Claude) ёрдамида тайёрланди · хато топсангиз, жавоб остида ёзинг",
    "ru": "Подготовлено ИИ (Claude) · нашли ошибку — напишите под ответом",
}
FOOTER_NOTES = NOTES
REACTION_ASK = {
    "uz": "Foydali bo'lsa, 👍 bosing",
    "uz_cyr": "Фойдали бўлса, 👍 босинг",
    "ru": "Если было полезно, поставьте 👍",
}
UZ_CYRILLIC = set("ЎўҚқҒғҲҳ")


def language_of(text: Any) -> Any:
    """'ru', 'uz_cyr' or 'uz' from the reply itself: its statement section, else its letters."""
    if re.search(r"\*\*Условие", text):
        return "ru"
    if re.search(r"\*\*Шарт", text):
        return "uz_cyr"
    letters = [c for c in re.sub(r"\$[^$]*\$", "", text) if c.isalpha()]
    cyr = [c for c in letters if "Ѐ" <= c <= "ӿ"]
    if letters and len(cyr) > len(letters) / 2:
        return "uz_cyr" if any(c in UZ_CYRILLIC for c in cyr) else "ru"
    return "uz"


# Owner decision of 2026-11-09 (DECISION-004): an answer that only these gates stopped goes to the group
# with a warning instead of to Saved; of the measured drafts, these gates stopped right answers.
WARNINGS = {
    "reading": {
        "uz": "⚠️ Rasmdagi shartni to'liq aniq o'qib bo'lmadi. Yechim yuqoridagi shartda yozilgandek o'qib "
        "bajarildi. Shart boshqacha bo'lsa, javob ostida yozing — qayta yechiladi.",
        "uz_cyr": "⚠️ Расмдаги шартни тўлиқ аниқ ўқиб бўлмади. Ечим юқоридаги шартда ёзилгандек ўқиб "
        "бажарилди. Шарт бошқача бўлса, жавоб остида ёзинг — қайта ечилади.",
        "ru": "⚠️ Условие на фото прочитано не полностью уверенно. Решение выполнено так, как условие "
        "записано выше. Если условие другое, напишите под ответом — решим заново.",
    },
    "calc": {
        "uz": "⚠️ Avtomatik hisob tekshiruvi bu yechimdagi tengliklardan birini tasdiqlay olmadi. "
        "Xato topsangiz, javob ostida yozing — qayta tekshiriladi.",
        "uz_cyr": "⚠️ Автоматик ҳисоб текшируви бу ечимдаги тенгликлардан бирини тасдиқлай олмади. "
        "Хато топсангиз, жавоб остида ёзинг — қайта текширилади.",
        "ru": "⚠️ Автоматическая проверка вычислений не смогла подтвердить одно из равенств в этом решении. "
        "Если найдёте ошибку, напишите под ответом — оно будет проверено заново.",
    },
    "chem": {
        "uz": "⚠️ Avtomatik kimyo tekshiruvi bu yechimdagi hisoblardan birini tasdiqlay olmadi. "
        "Xato topsangiz, javob ostida yozing — qayta tekshiriladi.",
        "uz_cyr": "⚠️ Автоматик кимё текшируви бу ечимдаги ҳисоблардан бирини тасдиқлай олмади. "
        "Хато топсангиз, жавоб остида ёзинг — қайта текширилади.",
        "ru": "⚠️ Автоматическая химическая проверка не смогла подтвердить один из расчётов в этом решении. "
        "Если найдёте ошибку, напишите под ответом — оно будет проверено заново.",
    },
}


def split_note(text: str) -> tuple[str, str]:
    """(text without its closing AI-note quote, language code) for a page that carries the note in its footer;
    the text is returned unchanged when it does not end with the note."""
    lang = language_of(text)
    tail = "> " + NOTES[lang]
    body = text.rstrip()
    if body.endswith(tail):
        return body[: -len(tail)].rstrip() + chr(10), lang
    return text, lang


def plain_math(x: Any) -> Any:
    """A checker finding as readers see math, without LaTeX: "1\\ \\text{MeV} = 1{,}6\\cdot10^{-13}: 1 ≠ 1.6e-13"
    went out raw in a group warning (fizika_masalayechim 108057, 2026-12-08)."""
    s = str(x)
    s = re.sub(r"\\frac\{([^{}]*)\}\{([^{}]*)\}", r"(\1)/(\2)", s)
    s = re.sub(r"\\(?:text|mathrm|operatorname)\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\(?:cdot|times)", "·", s).replace("{,}", ",").replace("\\%", "%")
    s = re.sub(r"\\sqrt", "√", s)
    s = re.sub(r"\\[ ,;:!]|~", " ", s)
    s = re.sub(r"\\[A-Za-z]+", "", s)
    s = re.sub(
        r"(\d(?:\.\d+)?)e([-+]?)0*(\d+)",
        lambda m: f"{m.group(1)}·10^{m.group(2).replace('+', '')}{m.group(3)}",
        s,
    )
    s = re.sub(r"[_{}\\]", "", s)
    return re.sub(r"\s+", " ", s).strip()


def with_warnings(text: Any, kinds: Any, details: Any = None) -> Any:
    """The reply with one warning quote per gate that let it through ("reading", "chem"), before the AI note.
    `details` ({kind: [what the gate could not confirm]}) names the first two (owner's choice of 2026-11-20)."""
    lang = language_of(text)
    for kind in kinds:
        if kind == "reading":
            # DECISION-013 (owner, 2026-11-23): no generic "could not read" banner; only the solver's own specific
            # sentence naming what was read as what, and nothing at all when it gave none
            note = ((details or {}).get("reading_note") or "").strip()
            if note and note not in text:
                text = text.rstrip() + "\n\n> ⚠️ " + note
            continue
        warning = WARNINGS[kind][lang]
        found = [plain_math(x) for x in (details or {}).get(kind) or []][:2]
        if found and ". " in warning:
            head, _, tail = warning.partition(". ")
            warning = f"{head}: {'; '.join(found)}. {tail}"
        if warning not in text:
            text = text.rstrip() + "\n\n> " + warning
    return text


def with_note(text: Any) -> Any:
    """The reply with the note as a closing quote; a reply that already ends with it is left alone."""
    note = NOTES[language_of(text)]
    if note in text:
        return text
    return text.rstrip() + "\n\n> " + note
