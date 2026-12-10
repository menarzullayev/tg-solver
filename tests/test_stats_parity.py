"""The owner's .stat report and chart texts read as before the Fluent move (0007 PR3c, stats slice).
The expected values are the f-strings the code used on master 724935c, with the same numbers, so a
changed character fails here."""

from tgsolver.modules.storage.domain import stats_text
from tgsolver.shared import i18n

DATA = {
    "first": None,
    "days": 7,
    "total": {
        "msgs": 1234,
        "tasks": 5,
        "answers": 10,
        "alive": 8,
        "deleted": 2,
        "drafts": 3,
        "checked": 4,
        "wait": 3.5,
        "thanks": 1,
        "cost": 1.2345,
    },
    "rows": [{"chat": "@g", "answers": 6}],
    "live": 2,
    "figures": 1,
    "priced": 4,
    "usage_from": None,
    "reasons": [("tekshiruv", 2)],
}


def _same(new: object, old: object) -> None:
    if new != old:
        raise AssertionError(f"{new!r} != {old!r}")


def test_period_texts() -> None:
    _same(stats_text.period_text(DATA), "oxirgi 7 kun")
    _same(stats_text.period_text({**DATA, "days": 1}), "bugun")
    since = {**DATA, "days": None, "first": None}
    _same(stats_text.period_text(since).startswith("boshidan (—) "), True)
    _same(stats_text.period_text(since).endswith(" gacha"), True)


def test_summary_text_is_the_old_text() -> None:
    t = DATA["total"]
    lines = ["📊 tg-solver statistikasi — oxirgi 7 kun", ""]
    lines.append("Guruhlar: 2 jonli, 1 faol")
    lines.append(
        f"Xabarlar: {stats_text._num(t['msgs'])} · masalalar: {stats_text._num(t['tasks'])}"
    )
    lines.append(
        f"Javoblar: {stats_text._num(t['answers'])} (turibdi {t['alive']}, o'chgan {t['deleted']})"
    )
    lines.append(
        f"Qoralama: {t['drafts']} · \"to'g'ri\" tekshiruv: {t['checked']} "
        f"· chizmali: {DATA['figures']}"
    )
    lines.append(f"Javob vaqti (mediana): {t['wait']:.1f} daq".replace(".", ","))
    lines.append(f'"Rahmat" reply\'lari: {t["thanks"]}')
    lines.append(
        f"Xarajat: ${t['cost']:.2f} · 1 javob ≈ ${t['cost'] / DATA['priced']:.2f}".replace(".", ",")
    )
    lines.append("Eng faol: @g (6 javob)")
    lines.append("Qoralama sabablari: tekshiruv 2")
    _same(stats_text.text(DATA), "\n".join(lines)[:1000])


def test_table_headers_and_chart_labels() -> None:
    _same(
        [
            "Guruh",
            "Jonli",
            "Xabar",
            "Odam",
            "Masala",
            "Javob",
            "Turibdi",
            "O'chgan",
            "Qoralama",
            "To'g'ri",
            "Kutish",
            "Rahmat",
            "Xarajat",
        ],
        [
            i18n.text(k)
            for k in (
                "stats-h-group",
                "stats-h-live",
                "stats-h-msgs",
                "stats-h-people",
                "stats-h-tasks",
                "stats-h-answers",
                "stats-h-alive",
                "stats-h-deleted",
                "stats-h-drafts",
                "stats-h-checked",
                "stats-h-wait",
                "stats-h-thanks",
                "stats-h-cost",
            )
        ],
    )
    _same(i18n.text("stats-total"), "JAMI")
    _same(i18n.text("stats-yes"), "ha")
    _same(i18n.text("stats-chart-answers"), "Javoblar")
    _same(i18n.text("stats-chart-cost"), "Xarajat, $")
    _same(i18n.text("stats-chart-daily"), "Kunlar bo'yicha (oxirgi 30 kun gacha)")
    _same(i18n.text("stats-chart-groups", period="bugun"), "Guruhlar — bugun")


def test_reason_labels_are_the_old_labels() -> None:
    old = {
        "draft_need_clarification": "aniqlashtirish kerak",
        "draft_cannot_solve": "yechib bo'lmaydi",
        "tekshiruv": "tekshiruv o'tmadi",
        "shart o'zgartirildi": "shart o'zgargan",
        "kimyo tekshiruvi": "kimyo tekshiruvi",
        "varaqda formula chizilmadi": "formula chizilmadi",
        "ishonch past": "ishonch past",
        "chizma so'ralgan, lekin chizma tekshiruvdan o'tmadi": "chizma o'tmadi",
        "takroriy e'tiroz": "takroriy e'tiroz",
    }
    for raw, label in old.items():
        _same(i18n.text(stats_text.REASONS[raw]), label)


def test_the_two_rare_texts() -> None:
    got = i18n.text("stats-usage-from", date="11-17"), i18n.text("stats-reason-other")
    if got != ("(xarajat 11-17 dan yozilgan)", "boshqa"):
        raise AssertionError(f"{got!r}")
