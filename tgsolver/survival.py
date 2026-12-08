"""Did our answer stay in the group? (owner, 2026-12-08 review)

KIMYO_S_A removed answers within minutes (952031, 951728); Milliy_Sertifikat_BMBA may delete hashtags (DECISION-021
item 4). Every reply posted in a chat of config "survival_check" is looked at again `SURVIVAL_DELAY` seconds later:
a removed one is logged and reported to the owner, and a second removal in a row turns that chat to drafts only
(`.live off <chat>`, reversible with `.live on <chat>`).
"""

import time
from typing import Any

SURVIVAL_DELAY = 600  # 10 minutes, as decided
SURVIVAL_WINDOW = (
    6 * 3600
)  # older answers are not looked at any more (a restart must not re-check a week)

SCHEMA = """CREATE TABLE IF NOT EXISTS survival (
    chat TEXT, msg_id INTEGER, checked REAL, alive INTEGER, PRIMARY KEY (chat, msg_id))"""


def due(conn: Any, chats: Any, now: Any = None) -> Any:
    """[(chat, first message id)] of replies in `chats` that are old enough and not checked yet."""
    now = now or time.time()
    if not chats:
        return []
    conn.execute(SCHEMA)
    marks = ",".join("?" * len(chats))
    rows = conn.execute(
        f"SELECT chat, first_id FROM sent WHERE kind='reply' AND deleted=0 AND chat IN ({marks}) "
        "AND created <= ? AND created >= ? GROUP BY chat, first_id",
        (*chats, now - SURVIVAL_DELAY, now - SURVIVAL_WINDOW),
    ).fetchall()
    done = {(c, m) for c, m in conn.execute("SELECT chat, msg_id FROM survival")}
    return [(c, m) for c, m in rows if (c, m) not in done]


def gone(result: Any, msg_id: Any) -> Any:
    """True when a get_messages result shows the message as removed (empty, or not returned at all)."""
    data = result.get("data") if isinstance(result, dict) else result
    if isinstance(data, dict):
        data = data.get("results") or data.get("data")
    for m in data or []:
        if isinstance(m, dict) and m.get("id") == msg_id:
            return bool(m.get("empty"))
    return True


def record(conn: Any, chat: Any, msg_id: Any, alive: Any, now: Any = None) -> Any:
    """Store the verdict; True when this removal is the second in a row in that chat."""
    conn.execute(SCHEMA)
    last = conn.execute(
        "SELECT alive FROM survival WHERE chat=? ORDER BY checked DESC LIMIT 1", (chat,)
    ).fetchone()
    conn.execute(
        "INSERT OR REPLACE INTO survival VALUES (?,?,?,?)",
        (chat, msg_id, now or time.time(), int(alive)),
    )
    conn.commit()
    return not alive and last is not None and last[0] == 0
