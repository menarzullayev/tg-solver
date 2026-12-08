"""How long do answers take, and where does the time go? Read-only: opens state.db with mode=ro.

Usage:  python tools/latency_report.py [--since "2026-11-24 06:00"] [--until "..."]  [--db PATH]

End to end = our reply (sent.created) minus the time of the LAST message of the request (messages.ts).
Stages come from the `usage` rows (one per model call, timestamped when the call ends):
  pre-triage  = first triage call end - last message   (event wake + settle + photo download + triage)
  solve       = last solve/repair call end - triage end
  verify      = last verify call end - solve end
  post        = reply posted - last model call end     (page drawing + upload + send)
`jobs.created` is the time a job FINISHED, not started: do not use it as a start (2026-11-24 mistake).
With the look ahead (DECISION-017) the triage call ends while the sender is still settling, so pre-triage no
longer includes it: compare periods with --since/--until (the baseline before 2026-11-24 06:00 is in the decision file).
"""

import argparse
import collections
import datetime
import os
import sqlite3
import statistics as st


def pct(v, p):
    v = sorted(v)
    return v[min(len(v) - 1, int(len(v) * p))] if v else float("nan")


def load(db, since, until):
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    mts = {
        (r[0], r[1]): (r[2], r[3]) for r in c.execute("SELECT chat, id, ts, media FROM messages")
    }
    usage = collections.defaultdict(list)
    for ts, chat, mid, stage, model in c.execute(
        "SELECT ts, chat, msg_id, stage, model FROM usage ORDER BY ts"
    ):
        usage[(chat, mid)].append((ts, stage, model))
    rows = []
    for chat, origin, batch, target, created in c.execute(
        "SELECT chat, origin_chat, batch_ids, target_id, created FROM sent WHERE kind='reply'"
    ):
        if created < since or created > until:
            continue
        ch = origin or chat
        try:
            ids = [int(x) for x in str(batch).split(",") if x.strip()]
        except ValueError:
            ids = [target]
        if not ids or (ch, ids[-1]) not in usage:
            continue
        t_msg = max((mts[(ch, i)][0] for i in ids if (ch, i) in mts), default=0)
        if not t_msg:
            continue
        rows.append(
            {
                "t_msg": t_msg,
                "sent": created,
                "u": usage[(ch, ids[-1])],
                "media": any(mts.get((ch, i), (0, None))[1] for i in ids),
            }
        )
    return rows


def report(rows, label):
    seg, tot = collections.defaultdict(list), []
    for r in rows:
        u = [x for x in r["u"] if r["t_msg"] - 5 <= x[0] <= r["sent"] + 5]
        tr = [x for x in u if x[1].startswith("triage")]
        if not tr:
            continue
        t1 = tr[0][0]
        solve = [x for x in u if x[1].startswith(("solve", "repair"))]
        ver = [x for x in u if x[1].startswith("verify")]
        seg["pre-triage (wake+settle+download+triage)"].append(t1 - r["t_msg"])
        prev = t1
        if solve:
            end = max(x[0] for x in solve)
            seg["solve (+repair)"].append(max(0, end - prev))
            prev = max(prev, end)
        if ver:
            end = max(x[0] for x in ver)
            seg["verify (+recheck)"].append(max(0, end - prev))
            prev = max(prev, end)
        seg["post (draw/render/send)"].append(max(0, r["sent"] - prev))
        tot.append(r["sent"] - r["t_msg"])
    tot = [t for t in tot if 0 < t < 7200]
    if not tot:
        print(f"== {label}: no answers with a usage trace in this period")
        return
    print(
        f"\n== {label}  n={len(tot)}  END-TO-END median {st.median(tot):.0f}s  p75 {pct(tot, 0.75):.0f}s  p90 {pct(tot, 0.9):.0f}s"
    )
    for k, v in seg.items():
        print(
            f"   {k:<42} median {st.median(v):5.1f}s  p75 {pct(v, 0.75):5.1f}s  p90 {pct(v, 0.9):6.1f}s  (n={len(v)})"
        )
    for th in (45, 60, 90, 120, 180):
        print(f"   answered within {th:3d}s: {100 * sum(t <= th for t in tot) / len(tot):4.0f}%")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.expanduser("~/.tg-solver/state.db"))
    ap.add_argument("--since", default="1970-01-01 00:00")
    ap.add_argument("--until", default="2999-01-01 00:00")
    a = ap.parse_args()
    ts = lambda s: datetime.datetime.strptime(s, "%Y-%m-%d %H:%M").timestamp()
    rows = load(a.db, ts(a.since), ts(a.until))
    report(rows, f"{a.since} .. {a.until}")
    report([r for r in rows if not r["media"]], "text-only requests")
    report([r for r in rows if r["media"]], "requests with a photo")


if __name__ == "__main__":
    main()
