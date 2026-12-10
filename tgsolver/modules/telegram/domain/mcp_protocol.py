"""The MCP protocol errors and the sender parsing of its messages (pure, 0007 L3 PR G)."""

import re
from typing import Any

SENDER_ID_MARK = re.compile(r"\[id=-?\d+\]")


def legacy_senders(payload: Any) -> Any:
    """Write every message's sender the way the older chigwell/telegram-mcp did:
    "Name (@user) [id=123]".

    Upstream (2026-11) puts only the name in "sender" and the id and username in "sender_id" and
    "username". The service reads ids, bot accounts ("(@...bot)") and its own messages from that one
    string, so the newer shape is folded back here, once, for every tool that returns messages.
    Messages already in the old shape are left alone."""
    if not isinstance(payload, dict):
        return payload
    rows = payload.get("results")
    if isinstance(rows, list):
        for m in rows:
            if not isinstance(m, dict) or m.get("sender_id") is None:
                continue
            sender = str(m.get("sender") or "")
            if SENDER_ID_MARK.search(sender):
                continue
            user = m.get("username")
            if user and f"(@{user})" not in sender:
                sender += f" (@{user})"
            m["sender"] = f"{sender} [id={m['sender_id']}]".strip()
    return payload


def account_answered(payload: Any) -> bool:
    """A get_me result that holds the account: {"ok": true, "data": ...}, or the older server's
    plain {"id": ...}. The servers report a failure as a normal result too, {"ok": false, "error":
    ...} or a text in many wordings ("Rate limit exceeded ..."), so only the good shapes are
    named."""
    return isinstance(payload, dict) and (payload.get("ok") is True or "id" in payload)


class McpError(RuntimeError):
    pass
