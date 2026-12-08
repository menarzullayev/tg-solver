"""What a watched group allows, read from Telegram once a day (DECISION-021, items 9 and 10).

slow: the group's slow mode in seconds (0 when off). can_react: False when members may not react, even though the
chat lists a reaction (Milliy_Sertifikat_BMBA). Only groups with a public username can be read; anything unreadable
keeps the last known answer, or "no limits".
"""

import logging
import time
from typing import Any

log = logging.getLogger("tgsolver")
REFRESH, RETRY = 24 * 3600, 3600
NO_LIMITS = {"slow": 0, "can_react": True}


class GroupRules:
    def __init__(self, call: Any, clock: Any = time.time) -> None:
        self.call, self.clock = call, clock
        self.seen: dict[Any, Any] = {}  # chat -> (next read at, rules)

    def get(self, chat: Any) -> Any:
        due, rules = self.seen.get(chat, (0, NO_LIMITS))
        if self.clock() < due:
            return rules
        try:
            rules, due = self.read(chat), self.clock() + REFRESH
            log.info(
                "%s: group rules: slow mode %s s, members may react: %s",
                chat,
                rules["slow"],
                rules["can_react"],
            )
        except Exception as e:
            log.warning("%s: group rules not read: %s", chat, e)
            due = self.clock() + RETRY
        self.seen[chat] = (due, rules)
        return rules

    def raw(self, method: Any, params: Any) -> Any:
        res = self.call("raw_call", {"method": method, "params": params})
        if not res.get("ok"):
            raise ValueError(str(res)[:200])
        return res["data"]["result"]

    def read(self, chat: Any) -> Any:
        found = self.raw("contacts.ResolveUsername", {"username": str(chat).lstrip("@")})["chats"][
            0
        ]
        full = self.raw(
            "channels.GetFullChannel",
            {
                "channel": {
                    "_": "types.InputChannel",
                    "channel_id": found["id"],
                    "access_hash": found["access_hash"],
                }
            },
        )
        mine = next(c for c in full["chats"] if c["id"] == found["id"])
        banned = any(
            (mine.get(k) or {}).get("send_reactions")
            for k in ("default_banned_rights", "banned_rights")
        )
        return {
            "slow": int(full["full_chat"].get("slowmode_seconds") or 0),
            "can_react": not banned,
        }
