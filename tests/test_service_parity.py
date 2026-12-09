"""The owner notices and the continued-list caption in service.py read as before the Fluent move
(0007 PR3c, service slice). Each old text is the f-string the code used on master 01968b2, with the
same arguments, composed the same way; a changed character fails here."""

from tgsolver.shared import i18n


def _same(new: str, old: str) -> None:
    if new != old:
        raise AssertionError(f"{new!r} != {old!r}")


def test_account_removed_notice() -> None:
    chat = "@g"
    old = (
        f"⚠️ **{chat}**: hisobingiz guruhdan chiqarilgan yoki guruh yopilgan. "
        f"Guruh kuzatuvdan avtomatik olindi, tarix saqlanadi.\n\n"
        f"Qayta qo'shish (yana a'zo bo'lgach): `.add {chat}`"
    )
    new = (
        i18n.text("service-account-removed", chat=chat)
        + "\n\n"
        + i18n.text("service-account-readd", chat=chat)
    )
    _same(new, old)


def test_continued_caption() -> None:
    _same(i18n.text("service-continued"), "Daftar ko'rinishi, davomi")


def test_command_needs_reply() -> None:
    name, chat, cid = "solve", "@g", 5
    old = (
        f"**tg-solver:** `.{name}` buyrug'i tegishli xabarga reply qilib yoziladi."
        f"\n\nBuyruq: https://t.me/{chat}/{cid}"
    )
    new = (
        i18n.text("service-command-needs-reply", name=name)
        + "\n\n"
        + i18n.text("service-command-link", chat=chat, id=cid)
    )
    _same(new, old)


def test_stat_usage() -> None:
    _same(i18n.text("service-stat-usage"), "Yozilishi: `.stat`, `.stat 7` yoki `.stat bugun`")


def test_reply_only_notice() -> None:
    name, chat, reply_to = "undo", "@g", 9
    old = (
        f"**tg-solver:** `.{name}` faqat tizim yuborgan javobga reply qilib yoziladi. "
        f"Hech narsa o'zgartirilmadi.\n\nXabar: https://t.me/{chat}/{reply_to}"
    )
    new = (
        i18n.text("service-reply-only", name=name)
        + "\n\n"
        + i18n.text("service-message-link", chat=chat, id=reply_to)
    )
    _same(new, old)


def test_fix_usage() -> None:
    old = (
        "**tg-solver:** `.fix` dan keyin nimani tuzatish kerakligini yozing, masalan "
        "`.fix javobni kasr ko'rinishida yoz`"
    )
    _same(i18n.text("service-fix-usage"), old)


def test_failed_request_report() -> None:
    chat, msg_id, error = "@g", 3, "x" * 400
    old = (
        f"**tg-solver: so'rov bajarilmadi**\n\nXabar: https://t.me/{chat}/{msg_id}\n\n"
        f"Xato: `{str(error)[:300]}`"
    )
    new = (
        i18n.text("service-failed-title")
        + "\n\n"
        + i18n.text("service-message-link", chat=chat, id=msg_id)
        + "\n\n"
        + i18n.text("service-failed-error", error=str(error)[:300])
    )
    _same(new, old)
