"""DECISION-018: the answer posted in a group also goes, as a cross-chat reply (Quote&Reply), to the private chat of the
person who posted the task.

Owner decisions of 2026-11-24: every asker, from the start (no control group); the same rich message as in the group
(text + notebook pages), no intro line; warned answers and dispute re-checks included, confirmations of other people's
solutions not; safety = automatic pause on Telegram flood errors or many refusals, and a person who writes "stop"
is never written to again. No daily cap and no night rule (owner's choice).

Never blocks or fails the group answer: the copy runs on its own single worker thread, one DM at a time, after the group
message is out. A write that ends in a timeout is NOT retried (it may have been delivered).
"""

import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

log = logging.getLogger("tgsolver")

PAUSE_FILE = "dm_pause.json"
PAUSE_SECONDS = 24 * 3600
REFUSAL_WINDOW, REFUSAL_LIMIT = 10, 5  # 5 refusals among the last 10 attempts pause the copies
GAP_SECONDS = 3.0  # politeness between two DMs (not a daily cap)

# a reply of the person that means "do not write to me": Uzbek (Latin), Russian, English
OPT_OUT = re.compile(
    r"(?<!\w)(stop|to['ʻ’`]?xtat\w*|toxtat\w*|yozmang\w*|menga\s+yozma\w*|bezovta\s+qil\w*|kerak\s+emas|"
    r"стоп|хватит|не\s+пиши\w*|не\s+беспокой\w*|отстань|отпис\w*|unsubscribe)(?!\w)",
    re.I,
)


def is_opt_out(text: Any) -> Any:
    """A short reply that means "stop writing to me". Long messages are questions or tasks, never an opt-out."""
    text = (text or "").strip()
    return 0 < len(text) <= 60 and OPT_OUT.search(text) is not None


def classify_error(text: Any) -> Any:
    """'flood' | 'blocked' | 'refused' | 'unknown' from the server's error text (Telegram RPC names)."""
    s = (text or "").upper()
    if (
        "PEER_FLOOD" in s
        or "FLOOD_WAIT" in s
        or "FLOODWAIT" in s
        or "FLOOD_PREMIUM_WAIT" in s
        or "SLOWMODE" in s
    ):
        return "flood"
    if "USER_IS_BLOCKED" in s:
        return "blocked"
    if any(
        k in s
        for k in (
            "PRIVACY",
            "USER_DEACTIVATED",
            "INPUT_USER_DEACTIVATED",
            "PEER_ID_INVALID",
            "USER_ID_INVALID",
            "USER_BOT",
            "CHAT_WRITE_FORBIDDEN",
            "USER_RESTRICTED",
            "CANNOT BE RESOLVED",
            "NOT FOUND",
        )
    ):
        return "refused"
    return "unknown"


class DMCopy:
    def __init__(self, svc: Any) -> None:
        self.svc = svc
        self.pool: Any = None

    # ---------- state ----------
    def enabled(self) -> Any:
        return bool(self.svc.cfg.get("dm_copy", False))

    def pause_until(self) -> Any:
        try:
            return float(
                json.loads((self.svc.data / PAUSE_FILE).read_text(encoding="utf-8")).get("until", 0)
            )
        except OSError, ValueError:
            return 0.0

    def pause(self, why: Any) -> Any:
        until = time.time() + PAUSE_SECONDS
        (self.svc.data / PAUSE_FILE).write_text(
            json.dumps({"until": until, "why": why}), encoding="utf-8"
        )
        self.svc.count("dm_paused")
        log.warning("dm copies paused for 24 h: %s", why)
        try:
            self.svc.send(
                self.svc.me,
                "⚠️ Lichkaga nusxa yuborish 24 soatga to'xtatildi.\n\nSabab: "
                + why[:300]
                + "\n\nGuruhga javob berish davom etadi. Qayta yoqish: `~/.tg-solver/dm_pause.json` ni o'chirish.",
            )
        except Exception as e:  # the alert must never break anything
            log.warning("dm pause alert not sent: %s", e)

    # ---------- who gets a copy ----------
    def recipient(self, chat: Any, target: Any, sender_id: Any) -> Any:
        """The person the group reply is addressed to: the author of the message it answers (`target`, the requester's
        own message). A third person whose photo the requester pointed at did not ask us and gets nothing; if the
        message is unknown the sender of the request is used."""
        try:
            rows = self.svc.store.rows(chat, [target])
            if rows and rows[0]["sender_id"]:
                return int(rows[0]["sender_id"])
        except Exception:
            pass
        return int(sender_id) if sender_id else 0

    def eligible(self, chat: Any, target: Any, asker: Any) -> Any:
        """(True, "") or (False, why)."""
        s = self.svc
        if not self.enabled():
            return False, "off"
        if s.rt.paused:
            return False, "paused"
        if time.time() < self.pause_until():
            return False, "dm paused"
        if chat not in s.rt.chats or s.is_me(chat) or str(chat).lstrip("-").isdigit():
            return False, "not a watched group"
        if not asker or asker < 0:
            return False, "no person (channel or unknown sender)"
        if (
            asker in s.owners
            or str(asker) in s.rt.blocked
            or asker in set(s.cfg.get("dm_ignore", []))
        ):
            return False, "owner, blocked or ignored"
        if s.store.dm_optout_has(asker):
            return False, "opted out"
        if s.store.dm_delivered(chat, target, asker):
            return False, "already delivered"
        return True, ""

    # ---------- delivery ----------
    def queue(
        self, chat: Any, target: Any, text: Any, photos: Any, answer_ids: Any, sender_id: Any
    ) -> Any:
        """Called after the group answer is posted. Returns at once; the copy is sent on the worker."""
        try:
            asker = self.recipient(chat, target, sender_id)
            ok, why = self.eligible(chat, target, asker)
            if not ok:
                if why != "off":
                    self.svc.count("dm_skipped")
                    log.info("%s/%s: no DM copy (%s)", chat, target, why)
                return False
            if self.pool is None:
                self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="dmcopy")
            self.pool.submit(
                self.deliver, chat, target, text, dict(photos or {}), list(answer_ids or []), asker
            )
            return True
        except Exception as e:
            log.warning("dm copy not queued: %s", e)
            return False

    def deliver(
        self, chat: Any, target: Any, text: Any, photos: Any, answer_ids: Any, asker: Any
    ) -> Any:
        s = self.svc
        ok, why = self.eligible(
            chat, target, asker
        )  # again: the state may have changed while it waited
        if not ok:
            return
        try:
            sent = s.send_answer(
                asker, text, reply_to=target, photos=photos, key=target, reply_chat=chat
            )
        except Exception as e:
            kind = classify_error(str(e))
            status = {"flood": "flood", "blocked": "refused", "refused": "refused"}.get(
                kind, "error"
            )
            s.store.dm_record(
                chat, target, asker, answer_ids, [], status, f"{type(e).__name__}: {e}"
            )
            s.count("dm_" + status)
            log.warning(
                "%s/%s: DM copy to %s failed (%s): %s", chat, target, asker, kind, str(e)[:200]
            )
            if kind == "blocked":
                s.store.dm_optout_add(asker, "blocked_us", "")
            elif kind == "refused":
                s.store.dm_optout_add(asker, "unreachable", str(e)[:100])
            if kind == "flood":
                self.pause(f"Telegram flood xatosi: {str(e)[:160]}")
            else:
                self.check_refusals()
            return
        s.store.dm_record(chat, target, asker, answer_ids, sent, "sent")
        s.count("dm_sent")
        log.info("%s/%s: DM copy sent to %s: %s", chat, target, asker, sent)
        time.sleep(GAP_SECONDS)

    def check_refusals(self) -> Any:
        recent = self.svc.store.dm_recent_statuses(REFUSAL_WINDOW)
        if (
            len(recent) >= REFUSAL_WINDOW
            and sum(1 for x in recent if x in ("refused", "error")) >= REFUSAL_LIMIT
        ):
            self.pause(f"so'nggi {REFUSAL_WINDOW} urinishdan {REFUSAL_LIMIT} tasi rad etildi/xato")

    def shutdown(self) -> Any:
        if self.pool is not None:
            self.pool.shutdown(wait=True)
            self.pool = None
