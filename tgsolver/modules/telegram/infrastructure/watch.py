"""Which chats to read this cycle: event-driven where the Telegram server offers it, polling otherwise.

Upstream chigwell/telegram-mcp (2026-11) keeps a numbered log of new messages (`wait_for_events`, a
long-poll that carries no text) and limits history reads to 24 per 30 s per account (FloodGate). Polling
ten groups every 15 s is 20 reads per 30 s before any context read, so the service waits for events and
reads only the chats that had one. Owner decision of 2026-11-10.

Every chat is read anyway on the first cycle, after a server restart or a gap in the event log, after
any error, every `full_sweep_seconds` as a safety net, and always when the server has no event tools
(the older fork): the service then polls exactly as before.
"""

import logging
import time
from typing import Any

log = logging.getLogger("tgsolver")


class Watcher:
    def __init__(
        self,
        call: Any,
        wait_seconds: float = 15.0,
        full_sweep_seconds: float = 300.0,
        clock: Any = time.monotonic,
        sleep: Any = time.sleep,
    ) -> None:
        self.call, self.wait_seconds, self.full_sweep_seconds, self.clock = (
            call,
            wait_seconds,
            full_sweep_seconds,
            clock,
        )
        self.sleep = sleep
        self.enabled = True  # turned off for good when the server has no wait_for_events
        self.boot, self.seq = None, 0
        self.last_sweep = None
        self.ids: dict[
            str, Any
        ] = {}  # chat name or id as the service writes it -> marked numeric id

    def chat_id(self, chat: Any, my_id: Any) -> Any:
        """The marked numeric id events use for a watched chat; None when it cannot be resolved."""
        if chat in self.ids:
            return self.ids[chat]
        if chat == "me":
            cid: int | None = int(my_id)
        elif str(chat).lstrip("-").isdigit():
            cid = int(chat)
        else:
            try:
                res = self.call("get_chat", {"chat_id": chat})
                cid = (
                    int(res["id"]) if isinstance(res, dict) and res.get("id") is not None else None
                )
            except Exception as e:
                log.warning("watch: no id for %s: %s", chat, e)
                cid = None
        if cid is not None:
            self.ids[chat] = cid
        return cid

    def due(self, chats: Any, my_id: Any, max_wait: Any = None) -> Any:
        """The chats to read now. Blocks up to wait_seconds while it waits for an event; `max_wait` (seconds)
        shortens that wait so the loop is awake exactly when a request finishes settling (2026-11-24: a batch
        that became ready between two long polls waited for the next one, up to wait_seconds)."""
        now = self.clock()
        wait = (
            self.wait_seconds
            if max_wait is None
            else max(1.0, min(self.wait_seconds, float(max_wait)))
        )
        sweep = self.last_sweep is None or now - self.last_sweep >= self.full_sweep_seconds
        if not self.enabled or sweep:
            if self.enabled:
                self._advance(timeout=0)  # keep the event position current before a full read
            self.last_sweep = now
            return list(chats)
        try:
            res = self.call(
                "wait_for_events",
                {"after_seq": self.seq, "boot": self.boot, "timeout": wait, "limit": 500},
                timeout=self.wait_seconds + 30,
            )
        except Exception as e:
            if "wait_for_events" in str(e) and (
                "Unknown tool" in str(e) or "not found" in str(e).lower()
            ):
                log.info("watch: the server has no event tools, polling every chat")
                self.enabled = False
            else:
                log.warning("watch: events unavailable this cycle (%s), reading every chat", e)
                self.sleep(
                    self.wait_seconds
                )  # the wait did not happen: pause here, or the loop spins
            self.last_sweep = now
            return list(chats)
        if not isinstance(res, dict) or "last_seq" not in res:
            log.warning("watch: unexpected event answer (%s), reading every chat", str(res)[:200])
            self.sleep(self.wait_seconds)
            self.last_sweep = now
            return list(chats)
        if res.get("reset") or res.get("gap"):
            self._take(res)
            log.info(
                "watch: event log %s, reading every chat",
                "restarted" if res.get("reset") else "has a gap",
            )
            self.last_sweep = now
            return list(chats)
        self._take(res)
        active = {int(e["chat_id"]) for e in res.get("events", []) if e.get("chat_id") is not None}
        return [c for c in chats if self.chat_id(c, my_id) in active]

    def _take(self, res: Any) -> Any:
        if isinstance(res, dict):
            self.boot = res.get("boot", self.boot)
            if res.get("last_seq") is not None:
                self.seq = int(res["last_seq"])

    def _advance(self, timeout: Any) -> Any:
        """Move the event position to "now" (after_seq=-1 replays nothing): every chat is read right after
        this, so earlier events are covered; events that arrive during the read come in the next wait and
        at worst make one chat be read again, which the store ignores."""
        try:
            res = self.call("wait_for_events", {"after_seq": -1, "timeout": timeout, "limit": 1})
        except Exception as e:
            if "wait_for_events" in str(e) and (
                "Unknown tool" in str(e) or "not found" in str(e).lower()
            ):
                log.info("watch: the server has no event tools, polling every chat")
                self.enabled = False
            return
        self._take(res)
