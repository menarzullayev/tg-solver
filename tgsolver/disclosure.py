"""The note closing every posted answer (owner decision of 2026-11-08).

About one answer in seven drew "which app is this? is it AI? ChatGPT?" replies. The owner chose to say
it plainly at the end of each solution, in groups and in private chats, instead of answering each time.
The wording is the owner's choice; it is added by code, so it never varies and is never left out.
"""
import re

NOTES = {
    "uz": "Yechim sun'iy intellekt (Claude) yordamida tayyorlandi va mustaqil tekshiruvdan o'tkazildi. "
          "Xato topsangiz, javob ostida yozing — qayta tekshiriladi.",
    "uz_cyr": "Ечим сунъий интеллект (Claude) ёрдамида тайёрланди ва мустақил текширувдан ўтказилди. "
              "Хато топсангиз, жавоб остида ёзинг — қайта текширилади.",
    "ru": "Решение подготовлено с помощью искусственного интеллекта (Claude) и прошло независимую проверку. "
          "Если найдёте ошибку, напишите под ответом — оно будет проверено заново.",
}
# DECISION-010 (2026-11-20, owner): on the notebook pages the note shrinks to one line beside the signature (the long
# closing quote is kept in rich messages and captions); and a caption invites a reaction.
FOOTER_NOTES = {
    "uz": "AI (Claude) yordamida tayyorlandi · xato topsangiz, javob ostida yozing",
    "uz_cyr": "AI (Claude) ёрдамида тайёрланди · хато топсангиз, жавоб остида ёзинг",
    "ru": "Подготовлено ИИ (Claude) · нашли ошибку — напишите под ответом",
}
REACTION_ASK = {"uz": "Foydali bo'lsa, 👍 bosing", "uz_cyr": "Фойдали бўлса, 👍 босинг", "ru": "Если было полезно, поставьте 👍"}
UZ_CYRILLIC = set("ЎўҚқҒғҲҳ")


def language_of(text):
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


def split_note(text):
    """(text without its closing AI-note quote, language code) for a page that carries the note in its footer;
    the text is returned unchanged when it does not end with the note."""
    lang = language_of(text)
    tail = "> " + NOTES[lang]
    body = text.rstrip()
    if body.endswith(tail):
        return body[:-len(tail)].rstrip() + chr(10), lang
    return text, lang


def with_warnings(text, kinds, details=None):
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
        found = [re.sub(r"[_{}]", "", str(x)) for x in (details or {}).get(kind) or []][:2]
        if found and ". " in warning:
            head, _, tail = warning.partition(". ")
            warning = f"{head}: {'; '.join(found)}. {tail}"
        if warning not in text:
            text = text.rstrip() + "\n\n> " + warning
    return text


def with_note(text):
    """The reply with the note as a closing quote; a reply that already ends with it is left alone."""
    note = NOTES[language_of(text)]
    if note in text:
        return text
    return text.rstrip() + "\n\n> " + note
