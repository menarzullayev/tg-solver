"""`python -m tgsolver.backlog`: the entry point. The queue is in
modules/scheduler/infrastructure/backlog.py."""

import argparse
import json
import time
from typing import Any

from tgsolver.modules.scheduler.infrastructure import backlog
from tgsolver.modules.solve.domain.smalltalk import is_small_talk
from tgsolver.modules.telegram.domain.messages import BOT_SENDER
from tgsolver.service import ROOT, Service


def skip(r: Any) -> bool:
    return (
        bool(BOT_SENDER.search(r["sender"] or ""))
        or (r["sender_id"] or 0) < 0
        or is_small_talk(r["text"], r["media"])
    )


def main() -> Any:
    ap = argparse.ArgumentParser(
        description=backlog.__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--days", type=float, default=7)
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args()
    svc = Service(json.loads((ROOT / "config.json").read_text(encoding="utf-8")))
    if args.report:
        return backlog.report(svc)
    found = backlog.candidates(svc.store, list(svc.rt.chats), time.time() - args.days * 86400, skip)
    state = svc.backlog.load()
    known = {(i["chat"], tuple(i["ids"])) for i in state["items"] + state["done"]}
    state["items"] += [{"chat": c, "ids": ids} for c, ids in found if (c, tuple(ids)) not in known]
    svc.backlog.save(state)
    print(f"{len(found)} unanswered stale requests, queue now {len(state['items'])}")
    return None


if __name__ == "__main__":
    main()
