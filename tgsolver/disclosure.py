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


def with_warnings(text, kinds):
    """The reply with one warning quote per gate that let it through ("reading", "chem"), before the AI note."""
    lang = language_of(text)
    for kind in kinds:
        warning = WARNINGS[kind][lang]
        if warning not in text:
            text = text.rstrip() + "\n\n> " + warning
    return text


def with_note(text):
    """The reply with the note as a closing quote; a reply that already ends with it is left alone."""
    note = NOTES[language_of(text)]
    if note in text:
        return text
    return text.rstrip() + "\n\n> " + note
