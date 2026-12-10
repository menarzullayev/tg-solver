"""One-day report on the notebook/figure/draft changes of DECISION-009..011.

    python tools/day_report.py [since "YYYY-MM-DD HH:MM"] [until "YYYY-MM-DD HH:MM"]

Defaults to everything since the service restart of 2026-11-20 03:22 (local time). Read-only: state.db is opened
with mode=ro, the service log is only read. Prints Markdown.
"""

import collections
import datetime
import json
import os
import re
import sys
from pathlib import Path

HOME = Path.home() / ".tg-solver"
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tgsolver.modules.runtime.domain.health_rules import parse_log_line  # noqa: E402
from tgsolver.modules.storage.infrastructure.store import Store  # noqa: E402

SINCE = "2026-11-20 03:22"


def parse(s):
    return datetime.datetime.strptime(s, "%Y-%m-%d %H:%M")


def main():
    since = parse(sys.argv[1] if len(sys.argv) > 1 else SINCE)
    until = parse(sys.argv[2]) if len(sys.argv) > 2 else datetime.datetime.now()
    a, b = since.timestamp(), until.timestamp()
    db = Store(HOME / "state.db", read_only=True)
    out = [
        f"# Kunlik hisobot: {since:%d.%m %H:%M} - {until:%d.%m %H:%M} ({(b - a) / 3600:.1f} soat)\n"
    ]

    jobs = db.jobs_between(a, b)
    oc = collections.Counter(j[0] for j in jobs)
    real = {k: v for k, v in oc.items() if k != "ignored"}
    out.append(
        f"## Ishlar\nKelgan murojaat (jami {len(jobs)}, shundan e'tiborsiz {oc.get('ignored', 0)}): "
        + (
            ", ".join(f"{k} {v}" for k, v in sorted(real.items(), key=lambda kv: -kv[1]))
            or "hali javob yo'q"
        )
    )
    drafts = [(d or "", c) for o, d, c in jobs if o == "draft"]
    if drafts:
        out.append("\nQoralamalar:")
        for d, c in drafts:
            out.append(f"- {c}: {d[:150].replace(chr(10), ' ')}")
    posted = oc.get("replied", 0) + oc.get("replied_assumed", 0) + oc.get("confirmed", 0)
    out.append(
        f"\nQoralama ulushi: {len(drafts)}/{posted + len(drafts)}"
        + (f" = {100 * len(drafts) / (posted + len(drafts)):.0f} %" if posted + len(drafts) else "")
    )

    sent = db.reply_rows_between(a, b)
    out.append(f"\n## Yuborilgan javoblar: {len(sent)}")
    tags = {"==": 0, "++": 0, "!!": 0}
    with_tag = with_figure = warned = 0
    for chat, text, fig in sent:
        t = text or ""
        n = {
            "==": len(re.findall(r"==.+?==", t)),
            "++": len(re.findall(r"(?<![\w+])\+\+(?=\S).+?(?<=\S)\+\+", t)),
            "!!": len(re.findall(r"(?<![\w!])!!(?=\S).+?(?<=\S)!!", t)),
        }
        for k, v in n.items():
            tags[k] += v
        with_tag += any(n.values())
        with_figure += bool(fig)
        warned += "Rasmdagi shartni" in t or "Avtomatik" in t and "tekshiruvi" in t
    if sent:
        out.append(
            f"- model teglari (==/++/!!): {tags['==']}/{tags['++']}/{tags['!!']}; teg qo'ygan javoblar {with_tag}/{len(sent)}"
        )
        out.append(f"- chizmali javoblar: {with_figure}/{len(sent)}; ogohlantirishli: {warned}")

    log = (HOME / "service.log").read_text(encoding="utf-8", errors="replace").splitlines()
    mine = []
    for ln in log:
        rec = parse_log_line(ln)
        if rec and a <= rec[0] <= b:
            when = (
                datetime.datetime.fromtimestamp(rec[0], datetime.UTC)
                .astimezone()
                .strftime("%Y-%m-%d %H:%M:%S")
            )
            mine.append(f"{when},000 {rec[1]} {rec[2]}")
    views = collections.Counter(
        re.search(r"drawn \((\w+) view\)", ln).group(1) for ln in mine if "drawn (" in ln
    )
    out.append(f"\n## Chizmalar (xizmat logi)\n- chizilgan turlar: {dict(views) or 'yo`q'}")
    for key, label in (
        ("skipped", "figure ... skipped"),
        ("no pencil", "no pencil version"),
        ("no handwritten pages", "no handwritten pages"),
        ("unrendered", "formula drawn as plain text"),
    ):
        n = sum(1 for ln in mine if label in ln)
        if n:
            out.append(f"- {label}: {n}")
    for ln in [x for x in mine if "figure" in x and "skipped" in x][:5]:
        out.append(f"  - {ln[24:200]}")
    counters = [ln for ln in mine if "step_repair" in ln]
    if counters:
        last = counters[-1]
        out.append(
            "\n## Qadam tuzatish\n- " + ", ".join(re.findall(r"(step_repair\w*[=:]\s*\d+)", last))
        )
    errs = collections.Counter(
        re.sub(r"\d+", "N", ln[24:110]) for ln in mine if " ERROR " in ln or "Traceback" in ln
    )
    out.append(f"\n## Xatolar logda: {sum(errs.values())}")
    for k, v in errs.most_common(6):
        out.append(f"- {v}x {k}")
    warns = collections.Counter(re.sub(r"\d+", "N", ln[24:120]) for ln in mine if " WARNING " in ln)
    for k, v in warns.most_common(6):
        out.append(f"- ogohlantirish {v}x {k}")

    use = db.usage_by_model_stage(a, b)
    out.append("\n## tg-solver o'z hisobi (usage jadvali)")
    tot = 0.0
    for m, s, n, c in sorted(use, key=lambda r: -(r[3] or 0)):
        tot += c or 0
        out.append(f"- {m}/{s}: {n} chaqiruv, ${c or 0:.2f}")
    out.append(f"- jami ${tot:.2f}")
    try:
        spend = json.loads((HOME / "api_spend.json").read_text(encoding="utf-8"))
        out.append(f"- API kunlik hisob (api_spend.json): {spend}")
    except OSError, ValueError:
        pass
    print("\n".join(out))


if __name__ == "__main__":
    main()
