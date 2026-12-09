"""The Uzbek replies after the Fluent move are the same characters as before (0007 PR3c).

Each expected value is a literal copied from tgsolver/control.py before the move (master 4e7e244),
with the f-string holes filled as the old code formatted them. A changed character fails here.
"""

from tgsolver.modules.telegram.domain import control_policy
from tgsolver.shared import i18n

# (key, arguments as the code passes them now, the old Uzbek text)
CASES = [
    (
        "control-paused",
        {},
        "To'xtatildi. Yangi xabarlar eslab qolinadi, lekin yechilmaydi. Davom ettirish: `.resume`",
    ),
    ("control-resumed", {"count": 3}, "Davom etdi. Navbatda 3 ta xabar."),
    ("control-conf-range", {}, "Chegara 0 dan 1 gacha son bo'lishi kerak, masalan `.conf 0.7`"),
    ("control-conf", {"value": "0.5"}, "Ishonch chegarasi: 0.5"),
    ("control-conf", {"value": "1.0"}, "Ishonch chegarasi: 1.0"),
    (
        "control-live-usage",
        {},
        "Yozilishi: `.live on` yoki `.live off`, guruh uchun `.live off guruh`",
    ),
    ("control-unknown-group", {"chat": "xyz"}, "Bunday guruh kuzatuvda yo'q: xyz"),
    ("control-chat-mode", {"chat": "@g", "mode": "jonli"}, "@g: jonli"),
    ("control-global-off", {}, "(umumiy rejim o'chiq: `.live on`)"),
    ("control-live-on", {}, "Jonli rejim: javoblar guruhga ketadi."),
    ("control-live-off", {}, "Qoralama rejimi: javoblar faqat sizga keladi."),
    ("control-list-empty", {}, "Kuzatuvda guruh yo'q. Qo'shish: `.add guruh`"),
    ("control-list-title", {}, "**Guruhlar**"),
    (
        "control-list-line",
        {"chat": "@g", "mode": "jonli", "replied": "2", "when": "09.12 10:00"},
        "`@g` — jonli, bugun 2 javob, oxirgi xabar 09.12 10:00",
    ),
    (
        "control-add-usage",
        {},
        "Yozilishi: `.add guruh` (username yoki t.me havolasi; taklif havolasi ishlamaydi)",
    ),
    ("control-already", {"chat": "@g"}, "@g allaqachon kuzatuvda."),
    ("control-not-found", {"chat": "@g"}, "@g topilmadi yoki o'qib bo'lmadi."),
    (
        "control-added",
        {"chat": "@g", "mode": "qoralama"},
        "@g qo'shildi (qoralama). Javob faqat shu paytdan keyingi xabarlarga beriladi.",
    ),
    ("control-folder-failed", {"error": "boom"}, "Folder: bajarilmadi (boom)"),
    ("control-removed", {"chat": "@g"}, "@g kuzatuvdan olindi. Tarix saqlanadi."),
    ("control-blocked-list", {"names": "Ali, Vali"}, "Bloklanganlar: Ali, Vali"),
    ("control-empty", {}, "bo'sh"),
    (
        "control-not-seen",
        {"arg": "@ali"},
        "@ali topilmadi: u kuzatilayotgan guruhlarda hali yozmagan. ID raqamini ham yozish mumkin.",
    ),
    ("control-self-block", {}, "O'zingizni bloklab bo'lmaydi."),
    ("control-blocked", {"label": "Ali"}, "Ali: endi avtomatik javob berilmaydi."),
    ("control-unblocked", {"label": "Ali"}, "Ali: blokdan chiqarildi."),
    ("control-status-title", {}, "**tg-solver holati**"),
    ("control-state-paused", {}, "pauzada"),
    ("control-state-running", {}, "ishlayapti"),
    ("control-mode-live", {}, "jonli"),
    ("control-mode-draft", {}, "qoralama"),
    ("control-status-state", {"state": "ishlayapti"}, "Holat: ishlayapti"),
    ("control-status-mode", {"mode": "jonli"}, "Rejim: jonli"),
    ("control-status-groups", {"groups": "yo'q"}, "Guruhlar: yo'q"),
    (
        "control-status-today",
        {"replied": "1", "draft": "2", "ignored": "3", "failed": "4"},
        "Bugun: 1 javob, 2 qoralama, 3 e'tiborsiz, 4 xato",
    ),
    ("control-status-last", {"when": "yo'q"}, "Oxirgi so'rov: yo'q"),
    ("control-status-conf", {"value": "0.5"}, "Ishonch chegarasi: 0.5"),
    ("control-status-queue", {"count": "7"}, "Navbatda: 7 ta xabar"),
    ("control-none", {}, "yo'q"),
]


def test_each_text_matches_the_old_string_exactly() -> None:
    for key, args, old in CASES:
        got = i18n.text(key, **args)
        if got != old:
            raise AssertionError(f"{key}: {got!r} != {old!r}")


def test_default_language_is_uzbek() -> None:
    # text() has no language argument: it renders the uz bundle, the language the bot answers in
    if i18n._bundle().locales != ["uz"]:
        raise AssertionError(f"bundle locales {i18n._bundle().locales}")


# the whole HELP reply, as it was in control.py before the move (master 1f5faa5), byte for byte
HELP_OLD = (
    "**tg-solver buyruqlari**\n\nSaved Messages da yoziladi:\n\n`.sta"
    "tus` — holat va bugungi natijalar\n`.pause` / `.resume` — to'"
    "xtatish va davom ettirish\n`.live on|off [guruh]` — guruhga y"
    "uborish yoki faqat qoralama\n`.list` — kuzatilayotgan guruhla"
    "r\n`.add guruh` / `.del guruh` — guruh qo'shish va olib tashl"
    "ash\n`.conf [0..1]` — ishonch chegarasi\n`.stat [kun|bugun]` —"
    " to'liq statistika: guruhlar jadvali va kunlar grafigi\n`.blo"
    "ck @user` / `.unblock @user` — odamga javob bermaslik\n`.send"
    " [izoh]` — qoralamaga reply: uni guruhga yuborish\n`.solve ht"
    "tps://t.me/guruh/123 [ko'rsatma]` — guruhga hech narsa yozma"
    "sdan, shu xabarni yechish\n`.mirror add @user [nom]` / `.mirr"
    "or del @user` / `.mirror list` — media nusxalanadigan odamla"
    "r\n\nGuruhda, xabarga reply qilib yoziladi:\n\n`.solve [ko'rsatm"
    "a]` — shu masalani yechish\n`.fix izoh` — tizim javobini tuza"
    "tib, yangisini yuborish\n`.undo` — tizim javobini o'chirish\n\n"
    "Istalgan kuzatiladigan guruhda reply'siz:\n\n`.stat [kun|bugun"
    "]` — to'liq statistika shu guruhga"
)


def test_help_reply_is_unchanged() -> None:
    if control_policy.help_text() != HELP_OLD:
        raise AssertionError("HELP text changed")
