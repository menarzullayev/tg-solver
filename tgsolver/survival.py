"""Did our answer stay in the group? (owner, 2026-12-08 review)

KIMYO_S_A removed answers within minutes (952031, 951728); Milliy_Sertifikat_BMBA may delete hashtags (DECISION-021
item 4). Every reply posted in a chat of config "survival_check" is looked at again `SURVIVAL_DELAY` seconds later:
a removed one is logged and reported to the owner, and a second removal in a row turns that chat to drafts only
(`.live off <chat>`, reversible with `.live on <chat>`).
"""

import time
from typing import Any

from sqlalchemy import delete, insert, select

from tgsolver.modules.storage.application.tables import sent, survival

SURVIVAL_DELAY = 600  # 10 minutes, as decided
SURVIVAL_WINDOW = (
    6 * 3600
)  # older answers are not looked at any more (a restart must not re-check a week)


def due(store: Any, chats: Any, now: Any = None) -> Any:
    """[(chat, first message id)] of replies in `chats` that are old enough and not checked yet."""
    now = now or time.time()
    if not chats:
        return []
    with store.db.transaction() as tx:
        rows = tx.tuples(
            select(sent.c.chat, sent.c.first_id)
            .where(
                sent.c.kind == "reply",
                sent.c.deleted == 0,
                sent.c.chat.in_(list(chats)),
                sent.c.created <= now - SURVIVAL_DELAY,
                sent.c.created >= now - SURVIVAL_WINDOW,
            )
            .group_by(sent.c.chat, sent.c.first_id)
        )
        done = set(tx.tuples(select(survival.c.chat, survival.c.msg_id)))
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


def record(store: Any, chat: Any, msg_id: Any, alive: Any, now: Any = None) -> Any:
    """Store the verdict; True when this removal is the second in a row in that chat."""
    with store.db.transaction() as tx:
        last = tx.tuples(
            select(survival.c.alive)
            .where(survival.c.chat == chat)
            .order_by(survival.c.checked.desc())
            .limit(1)
        )
        tx.run(delete(survival).where(survival.c.chat == chat, survival.c.msg_id == msg_id))
        tx.run(
            insert(survival).values(
                chat=chat, msg_id=msg_id, checked=now or time.time(), alive=int(alive)
            )
        )
    return not alive and bool(last) and last[0][0] == 0
