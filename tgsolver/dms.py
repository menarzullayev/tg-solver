"""Private chats the service answers in (owner decision of 2026-11-09).

Only people who are not in the owner's contacts: students who came from a group. Family, friends and
colleagues are contacts, so their chats are never read, not even by triage. Bots, Telegram's own
service accounts and the owner's accounts are left out too. A chat where the owner wrote in the last
half hour is the owner's own conversation: the service stays out of it.
"""

import re
import time
from typing import Any

SERVICE_IDS = {777000, 93372553, 42777}  # Telegram notifications, BotFather, Telegram
BOT_NAME = re.compile(r"bot$", re.I)


TASK_WORDS = re.compile(
    r"masala|misol|yech|ishla(?:b|ng|sh|y)|topi?ng|hisobla|isbotla|soddalashtir|tenglama|tengsizlik|funksiya|hosila|integral|"
    r"limit|determinant|matritsa|vektor|test|savol|variant|javob|formula|grafik|chizma|kimyo|fizika|matematik|"
    r"geometri|algebra|mol\b|gramm?\b|massa|tezlik|kuch\b|energiya|zaryad|reaksiya|eritma|"
    r"задач|реш|найд|вычисл|уравнен|пример|ечим|масала|мисол|топинг",
    re.I,
)
MATH_TEXT = re.compile(
    r"\d\s*[-+*/^=<>≤≥√]\s*[\dxyzabn(]|[=<>≤≥]\s*\d|[√∫∑π]|\b[a-z]\s*\^|\b(sin|cos|tg|ln|log)\b",
    re.I,
)


def looks_like_a_task(text: Any, media: Any) -> Any:
    """Kept from a private chat: a picture, or text that reads like a problem. Everything else in such a
    chat (greetings, personal talk) is not stored at all (owner decision of 2026-11-09)."""
    if media and (media == "photo" or re.search(r"\.(jpe?g|png|webp|pdf)$", str(media), re.I)):
        return True
    text = text or ""
    return bool(TASK_WORDS.search(text) or MATH_TEXT.search(text))


def parse_ids(text: Any) -> Any:
    """'Contact IDs: 1295, 0, 46438, 0, ...' -> {1295, 46438, ...} (the zeros are padding)."""
    return {int(x) for x in re.findall(r"\d+", str(text).split(":", 1)[-1]) if int(x) > 0}


class DMWatch:
    def __init__(self, svc: Any) -> None:
        self.svc = svc
        cfg = svc.cfg
        self.enabled = cfg.get("watch_dms", False)  # config.json turns it on
        self.scan_every = cfg.get("dm_scan_seconds", 60)
        self.contacts_every = cfg.get("dm_contacts_seconds", 600)
        self.grace = cfg.get(
            "dm_grace_seconds", 600
        )  # a first message this recent is still answered
        self.owner_quiet = cfg.get("dm_owner_quiet_seconds", 1800)
        self.ignore = {int(x) for x in cfg.get("dm_ignore", [])}
        self.active: dict[str, float] = {}  # chat id (str) -> when it was first seen
        self.contacts: set[Any] = set()
        self.contacts_at, self.scanned_at = 0.0, 0.0

    def refresh_contacts(self) -> Any:
        if time.time() - self.contacts_at < self.contacts_every and self.contacts:
            return
        contacts = parse_ids(self.svc.tg.call("get_contact_ids", {}))
        if not contacts:
            # an empty list would make every family chat look like a stranger's: read none instead
            raise RuntimeError("contact list came back empty")
        self.contacts, self.contacts_at = contacts, time.time()

    def allowed(self, chat: Any) -> Any:
        """A private chat the service may read: a person, not a contact, not a bot, not the owner."""
        uid = chat.get("chat_id")
        if chat.get("type") != "User" or not isinstance(uid, int) or uid <= 0:
            return False
        if uid in SERVICE_IDS or uid in self.ignore or uid in self.svc.owners:
            return False
        if BOT_NAME.search(chat.get("username") or ""):
            return False
        return uid not in self.contacts

    def scan(self) -> Any:
        """Update the set of private chats to poll; the newest chats come first in the list."""
        if not self.enabled or time.time() - self.scanned_at < self.scan_every:
            return list(self.active)
        self.scanned_at = time.time()
        self.refresh_contacts()
        res = self.svc.tg.call("list_chats", {"limit": 40})
        chats = res.get("results", []) if isinstance(res, dict) else []
        for c in chats:
            key = str(c.get("chat_id"))
            if self.allowed(c):
                self.active.setdefault(key, time.time())
            else:
                self.active.pop(key, None)  # became a contact, for instance
        return list(self.active)

    def since(self, chat: Any) -> Any:
        """Messages written before this are history; a student's first message just before the chat was
        noticed still gets an answer."""
        return self.active.get(chat, time.time()) - self.grace

    def owner_busy(self, chat: Any) -> Any:
        """The owner wrote here in the last half hour: it is the owner's conversation."""
        # the service's own answers are 'me' too: only what the owner typed counts
        row = self.svc.store.db.execute(
            "SELECT max(ts) FROM messages WHERE chat=? AND status='me' AND id NOT IN "
            "(SELECT msg_id FROM sent WHERE chat=?)",
            (chat, chat),
        ).fetchone()
        return bool(row and row[0] and time.time() - row[0] < self.owner_quiet)
