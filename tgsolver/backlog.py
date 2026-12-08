"""DECISION-021 items 14 and 17: tasks of the last days that were skipped as stale and that nobody answered get a full
solution, posted as a reply to the original message, one at a time and behind the live requests.

    python -m tgsolver.backlog [--days 7]     write the queue (data_dir/backlog.json); the running service works it off
    python -m tgsolver.backlog --report       what became of each item
"""

import argparse
import json
import logging
import time
from pathlib import Path
from typing import Any, cast

from . import llm

log = logging.getLogger("tgsolver")
NEIGHBOUR_SECONDS = 180  # one person's messages closer than this belong to one request
RETRY_SECONDS, MAX_TRIES = 1800, 3


def answered(store: Any, chat: Any, rows: Any) -> Any:
    """Somebody replied with text or a picture to these messages, or to the message they reply to."""
    sender = rows[0]["sender_id"]
    ids = [r["id"] for r in rows]
    ids += [r["reply_to"] for r in rows if r["reply_to"]]
    found = store.db.execute(
        f"SELECT text, media FROM messages WHERE chat=? AND sender_id!=? AND reply_to IN ({','.join('?' * len(ids))})",
        (chat, sender, *ids),
    ).fetchall()
    if any(r["media"] or any(c.isalnum() for c in (r["text"] or "")) for r in found):
        return True
    return bool(store.replies_about(chat, ids))


def candidates(store: Any, chats: Any, since: Any, skip: Any = lambda row: False) -> Any:
    """[(chat, [message ids])] of stale requests written after `since` and still unanswered, oldest first. A stale job
    may hold everything one person wrote during a long stop, so it is split where they paused."""
    out = []
    for chat in chats:
        stale: set[Any] = set()
        for job in store.db.execute(
            "SELECT msg_ids FROM jobs WHERE chat=? AND outcome='stale'", (chat,)
        ):
            stale.update(int(i) for i in job["msg_ids"].split(",") if i)
        if not stale:
            continue
        rows = [r for r in store.rows(chat, sorted(stale)) if r["ts"] >= since]
        groups: list[Any] = []
        for r in sorted(rows, key=lambda r: (r["sender_id"], r["id"])):
            last = groups[-1][-1] if groups else None
            if (
                last
                and last["sender_id"] == r["sender_id"]
                and r["ts"] - last["ts"] <= NEIGHBOUR_SECONDS
            ):
                groups[-1].append(r)
            else:
                groups.append([r])
        out += [
            (g[0]["ts"], chat, [r["id"] for r in g])
            for g in groups
            if not all(skip(r) for r in g) and not answered(store, chat, g)
        ]
    return [(chat, ids) for _, chat, ids in sorted(out)]


class Backlog:
    def __init__(self, svc: Any, clock: Any = time.time) -> None:
        self.svc, self.clock = svc, clock
        self.path = Path(svc.data) / "backlog.json"
        self.running = False
        self.wait_until = 0

    def load(self) -> Any:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"items": [], "done": []}

    def save(self, state: Any) -> Any:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def add_job(self, groups: Any, busy: Any) -> Any:
        """One backlog item at a time, only in a chat that has nothing else to do."""
        if self.running or self.clock() < self.wait_until or not self.path.exists():
            return
        for item in self.load()["items"]:
            chat = item["chat"]
            if (
                chat in busy
                or chat in groups
                or chat not in self.svc.rt.chats
                or not self.svc.rt.is_live(chat)
            ):
                continue
            rows = self.svc.store.rows(chat, item["ids"])
            self.running = True
            groups[chat] = [
                (rows or [{"chat": chat, "id": item["ids"][-1]}], lambda: self.run(item, rows))
            ]
            return

    def run(self, item: Any, rows: Any) -> Any:
        """Never raises: the normal retry queue is for live messages. A model error happens before anything is sent,
        so it is tried again later; any other error drops the item, because the answer may already be in the group."""
        try:
            outcome: str | None = "gone"
            if rows and answered(self.svc.store, item["chat"], rows):
                outcome = "answered_meanwhile"
            elif rows:
                self.svc.process(rows, late=True)
                job = self.svc.store.db.execute(
                    "SELECT outcome FROM jobs WHERE chat=? ORDER BY job DESC LIMIT 1",
                    (item["chat"],),
                ).fetchone()
                outcome = job["outcome"] if job else "unknown"
        except llm.LLMError as e:
            log.warning("backlog %s/%s: %s", item["chat"], item["ids"], e)
            self.wait_until = self.clock() + RETRY_SECONDS
            item["tries"] = item.get("tries", 0) + 1
            outcome = "failed" if item["tries"] >= MAX_TRIES else None
        except Exception as e:
            log.exception("backlog %s/%s failed", item["chat"], item["ids"])
            outcome = f"error: {e}"[:200]
        finally:
            self.running = False
        state = self.load()
        key = (item["chat"], item["ids"])
        state["items"] = [i for i in state["items"] if (i["chat"], i["ids"]) != key]
        if outcome is None:
            state["items"].append(item)  # to the back of the queue
        else:
            state["done"].append({**item, "outcome": outcome})
        self.save(state)
        total = len(state["done"]) + len(state["items"])
        log.info(
            "backlog progress: %s/%s (%.1f%%), last %s/%s -> %s",
            len(state["done"]),
            total,
            100 * len(state["done"]) / total,
            item["chat"],
            item["ids"],
            outcome or "retry later",
        )


def report(svc: Any) -> Any:
    state = svc.backlog.load()
    print(f"left {len(state['items'])}, done {len(state['done'])}")
    for d in state["done"]:
        posted = [
            r["msg_id"]
            for r in svc.store.db.execute(
                f"SELECT msg_id FROM sent WHERE chat=? AND kind='reply' AND target_id IN ({','.join('?' * len(d['ids']))})",
                (d["chat"], *d["ids"]),
            )
        ]
        print(
            d["chat"],
            ",".join(map(str, d["ids"])),
            d["outcome"],
            ",".join(map(str, posted)) or "-",
            sep=" | ",
        )


def main() -> Any:
    from .service import BOT_SENDER, ROOT, Service, is_small_talk

    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--days", type=float, default=7)
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args()
    svc = cast(Any, Service)(json.loads((ROOT / "config.json").read_text(encoding="utf-8")))
    if args.report:
        return report(svc)
    skip = lambda r: (
        bool(BOT_SENDER.search(r["sender"] or ""))
        or (r["sender_id"] or 0) < 0
        or cast(Any, is_small_talk)(r["text"], r["media"])
    )
    found = candidates(svc.store, list(svc.rt.chats), time.time() - args.days * 86400, skip)
    state = svc.backlog.load()
    known = {(i["chat"], tuple(i["ids"])) for i in state["items"] + state["done"]}
    state["items"] += [{"chat": c, "ids": ids} for c, ids in found if (c, tuple(ids)) not in known]
    svc.backlog.save(state)
    print(f"{len(found)} unanswered stale requests, queue now {len(state['items'])}")


if __name__ == "__main__":
    main()
