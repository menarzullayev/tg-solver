"""A reaction on a request while it is being solved (owner decision of 2026-11-09).

An answer takes about two minutes and the person saw nothing in between. Now, once triage calls a
message a task, the account puts a reaction on it, and when the answer is posted the reaction becomes
a "done" one. A request that ends any other way (draft, question, deleted photo, failure) has it
taken off again, so nobody waits for an answer that will not come.

Groups choose which reactions they allow; measured on 2026-11-09, 👀 was allowed in 4 of 12 groups
and 👍 in 11. So each group gets the first allowed one of a short list; ✅ is not a Telegram reaction,
so "done" is 👍 where allowed. The allowed set is read once a day per group (get_available_reactions,
a read-only tool of the local chigwell fork). Reactions never block or fail an answer.
"""

import json
import logging
import time
from collections.abc import Callable, Iterable
from typing import Any

log = logging.getLogger("tgsolver")
ACCEPTED = ("👀", "✍", "🤔", "👍")
DONE = ("👍", "👌", "💯", "🔥")
REFRESH = 24 * 3600


def pick(allowed: Any, ladder: Any) -> Any:
    """The first reaction of the ladder the chat allows; None when it allows none of them."""
    if not allowed:
        return None
    mode = allowed.get("mode")
    if mode in ("all", "default"):
        return ladder[0]
    if mode == "some":
        return next((e for e in ladder if e in allowed.get("emoji", [])), None)
    return None


def parse(result: Any) -> Any:
    """The tool's JSON, whether it comes back as text, as a dict, or wrapped in {"result": ...}."""
    if isinstance(result, dict) and isinstance(result.get("result"), str):
        result = result["result"]
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except ValueError:
            return None
    return result if isinstance(result, dict) and "mode" in result else None


class Reactions:
    def __init__(
        self,
        call: Callable[[str, dict[str, Any]], Any],
        enabled: bool = True,
        clock: Callable[[], float] = time.time,
        off: Iterable[str] = (),
        may_react: Callable[[str], bool] = lambda chat: True,
    ) -> None:
        self.call, self.enabled, self.clock = call, enabled, clock
        self.may_react = may_react  # False: the group forbids members to react (DECISION-021)
        self.off = {
            str(c).lower() for c in off
        }  # members may not react there, though the chat lists a reaction (2026-11-26)
        self.allowed: dict[str, tuple[float, Any]] = {}  # chat -> (read at, parsed setting or None)
        self.placed: dict[tuple[str, Any], str] = {}  # (chat, message id) -> emoji on it now

    def setting(self: Any, chat: Any) -> Any:
        seen = self.allowed.get(chat)
        if seen and self.clock() - seen[0] < REFRESH:
            return seen[1]
        try:
            info = parse(self.call("get_available_reactions", {"chat_id": chat}))
        except Exception as e:
            log.warning("reactions: cannot read the setting of %s: %s", chat, e)
            info = None
        self.allowed[chat] = (self.clock(), info)
        return info

    def _send(self: Any, chat: Any, msg_id: Any, emoji: Any) -> Any:
        try:
            res = str(
                self.call("send_reaction", {"chat_id": chat, "message_id": msg_id, "emoji": emoji})
            )
        except Exception as e:
            log.warning("reactions: %s/%s %s: %s", chat, msg_id, emoji, e)
            return False
        ok = res.startswith("Reaction")
        if not ok:
            log.warning("reactions: %s/%s %s: %s", chat, msg_id, emoji, res[:200])
        return ok

    def accept(self: Any, chat: Any, msg_id: Any) -> Any:
        """The request is being solved. Returns the emoji placed, or None."""
        if not self.enabled or str(chat).lower() in self.off or not self.may_react(chat):
            return None
        emoji = pick(self.setting(chat), ACCEPTED)
        if emoji and self._send(chat, msg_id, emoji):
            self.placed[(chat, msg_id)] = emoji
            return emoji
        return None

    def finish(self: Any, chat: Any, msg_id: Any, answered: Any) -> Any:
        """The answer is posted (a "done" reaction) or the request ended without one (taken off)."""
        before = self.placed.pop((chat, msg_id), None)
        if before is None:
            return None
        if answered:
            emoji = pick(self.setting(chat), DONE)
            if emoji and (emoji == before or self._send(chat, msg_id, emoji)):
                return emoji
        try:
            self.call("remove_reaction", {"chat_id": chat, "message_id": msg_id})
        except Exception as e:
            log.warning("reactions: cannot take off %s/%s: %s", chat, msg_id, e)
        return None
