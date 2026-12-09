"""Which emoji to use and how the reaction list is read (pure, 0007 L3 PR F)."""

import json
from typing import Any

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
