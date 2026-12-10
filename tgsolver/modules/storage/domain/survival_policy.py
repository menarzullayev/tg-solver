"""The survival rule: when a message counts as gone, the delay and the window (0007 L3 PR E)."""

from typing import Any

SURVIVAL_DELAY = 600  # 10 minutes, as decided
SURVIVAL_WINDOW = (
    6 * 3600
)  # older answers are not looked at any more (a restart must not re-check a week)


def gone(result: Any, msg_id: Any) -> Any:
    """True when a get_messages result shows the message as removed (empty or not returned), None
    when it is no such result: the server returns a failure as {"ok": false, ...} or as a text."""
    data = result
    if isinstance(data, dict):
        data = None if data.get("ok") is False else data.get("data")
    if isinstance(data, dict):
        data = data.get("results", data.get("data"))
    if not isinstance(data, list):
        return None
    for m in data:
        if isinstance(m, dict) and m.get("id") == msg_id:
            return bool(m.get("empty"))
    return True
