"""Private chats the service answers in (owner decision of 2026-11-09).

Only people who are not in the owner's contacts: students who came from a group. Family, friends and
colleagues are contacts, so their chats are never read, not even by triage. Bots, Telegram's own
service accounts and the owner's accounts are left out too. A chat where the owner wrote in the last
half hour is the owner's own conversation: the service stays out of it.
"""

import logging
import time
from typing import Any

from tgsolver.modules.telegram.domain.dm_watch_policy import (
    BOT_NAME,
    SERVICE_IDS,
    parse_ids,
)

log = logging.getLogger("tgsolver")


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
        try:
            contacts = parse_ids(self.svc.tg.call("get_contact_ids", {}))
            if not contacts:
                raise RuntimeError("the answer is not a contact list")
        except Exception as e:
            if self.contacts:  # the last valid list stays in use; the next scan asks again
                log.warning("contacts not refreshed: %s", e)
                return
            # without a list every family chat would look like a stranger's: read none instead
            self.active.clear()
            raise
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

    def must_wait(self) -> bool:
        """A stored request of a private chat waits while there is no valid contact list."""
        return self.enabled and not self.contacts

    def is_contact(self, chat: Any) -> bool:
        return self.enabled and int(chat) in self.contacts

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
        last = self.svc.store.owner_last_ts(chat)
        return bool(last and time.time() - last < self.owner_quiet)
