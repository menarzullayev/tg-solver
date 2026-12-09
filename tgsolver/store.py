"""State: every seen message, and one job row per processed request (SQLAlchemy Core, see db.py)."""

import re
import time
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Column,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    and_,
    bindparam,
    delete,
    desc,
    func,
    insert,
    select,
    update,
)

from .db import Database, Tx

metadata = MetaData()

# Table and column names are the live state.db ones: an old file keeps working (Alembic 0001 creates only
# what is missing, 0008.43).
messages = Table(
    "messages",
    metadata,
    Column("chat", String(255), primary_key=True),
    Column("id", Integer, primary_key=True, autoincrement=False),
    Column("sender_id", Integer),
    Column("sender", Text),
    Column("ts", Float),
    Column("text", Text),
    Column("media", Text),
    Column("reply_to", Integer),
    Column("status", Text),
)
sent = Table(
    "sent",
    metadata,
    Column("chat", String(255), primary_key=True),
    Column("msg_id", Integer, primary_key=True, autoincrement=False),
    Column("first_id", Integer),
    Column("kind", String(64)),
    Column("origin_chat", Text),
    Column("target_id", Integer),
    Column("batch_ids", Text),
    Column("text", Text),
    Column("figure", Text),
    Column("created", Float),
    Column("deleted", Integer, server_default="0"),
)
jobs = Table(
    "jobs",
    metadata,
    Column("job", Integer, primary_key=True),
    Column("chat", Text),
    Column("sender_id", Integer),
    Column("msg_ids", Text),
    Column("created", Float),
    Column("outcome", Text),
    Column("detail", Text),
    Column("answer", Text),
    sqlite_autoincrement=True,
)
usage = Table(
    "usage",
    metadata,
    Column("ts", Float),
    Column("chat", Text),
    Column("msg_id", Integer),
    Column("stage", Text),
    Column("model", Text),
    Column("input", Integer),
    Column("cache_create", Integer),
    Column("cache_read", Integer),
    Column("output", Integer),
    Column("cost", Float),
)
dm_out = Table(
    "dm_out",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("ts", Float),
    Column("group_chat", Text),
    Column("task_msg", Integer),
    Column("asker_id", Integer),
    Column("answer_ids", Text),
    Column("dm_ids", Text),
    Column("status", Text),
    Column("error", Text),
    sqlite_autoincrement=True,
)
health_alerts = Table(
    "health_alerts",
    metadata,
    Column("type", String(255), primary_key=True),
    Column("first_seen", Float),
    Column("last_sent", Float),
    Column("state", Text),
)
survival = Table(
    "survival",
    metadata,
    Column("chat", String(255), primary_key=True),
    Column("msg_id", Integer, primary_key=True, autoincrement=False),
    Column("checked", Float),
    Column("alive", Integer),
)
dm_optout = Table(
    "dm_optout",
    metadata,
    Column("user_id", Integer, primary_key=True, autoincrement=False),
    Column("ts", Float),
    Column("reason", Text),
    Column("text", Text),
)

# Prebuilt statements for the hot paths: a new statement object costs ~0.1 ms of cache-key work per call.
_LAST_ID = select(func.max(messages.c.id)).where(messages.c.chat == bindparam("chat"))
_MESSAGE_EXISTS = select(messages.c.id).where(
    messages.c.chat == bindparam("chat"), messages.c.id == bindparam("id")
)
_MESSAGE_INSERT = insert(messages).values(
    chat=bindparam("chat"),
    id=bindparam("id"),
    sender_id=bindparam("sender_id"),
    sender=bindparam("sender"),
    ts=bindparam("ts"),
    text=bindparam("text"),
    media=bindparam("media"),
    reply_to=bindparam("reply_to"),
    status=bindparam("status"),
)

SENDER_ID = re.compile(r"\[id=(-?\d+)\]\s*$")


def parse_sender(sender: str) -> Any:
    """'Name (@user) [id=123]' -> (123, 'Name (@user)')."""
    m = SENDER_ID.search(sender or "")
    if not m:
        return 0, (sender or "").strip()
    return int(m.group(1)), sender[: m.start()].strip()


def sender_of(message: dict[str, Any]) -> Any:
    """(sender id, display name) of a message from the Telegram server. Newer chigwell/telegram-mcp sends
    the id in its own "sender_id" field and only the name in "sender"; the older one writes
    "Name (@user) [id=123]". Both are read, the separate field first (2026-11-10)."""
    sid, name = parse_sender(message.get("sender", ""))
    raw = message.get("sender_id")
    try:
        return (int(raw) if raw is not None and str(raw).lstrip("-").isdigit() else sid), name
    except TypeError, ValueError:
        return sid, name


def _ids(text: Any) -> list[int]:
    return [int(i) for i in (text or "").split(",") if i.strip().isdigit()]


def _group(rows: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    groups: dict[Any, list[dict[str, Any]]] = {}
    for r in rows:
        groups.setdefault((r["chat"], r["sender_id"]), []).append(r)
    return list(groups.values())


def _request_of(tx: Tx, chat: Any, msg_id: Any) -> list[int]:
    """The message ids of the request that our posted reply `msg_id` (any part) answered, or []."""
    rows = tx.rows(
        select(sent.c.target_id, sent.c.batch_ids).where(
            sent.c.chat == chat, sent.c.msg_id == msg_id, sent.c.kind == "reply"
        )
    )
    if not rows:
        return []
    return sorted({rows[0]["target_id"], *_ids(rows[0]["batch_ids"])} - {None})


class Store:
    def __init__(self, path: Any, read_only: bool = False) -> None:
        """`path`: a state.db file, or a DATABASE_URL of any dialect. `read_only`: reports on a live file."""
        self.db = Database(path, metadata, read_only=read_only)

    def close(self) -> None:
        self.db.close()

    def add_usage(
        self, chat: Any, msg_id: Any, stage: Any, model: Any, used: Any, now: Any = None
    ) -> Any:
        with self.db.transaction() as tx:
            tx.run(
                insert(usage).values(
                    ts=now or time.time(),
                    chat=chat,
                    msg_id=msg_id,
                    stage=stage,
                    model=model,
                    input=used["input"],
                    cache_create=used["cache_create"],
                    cache_read=used["cache_read"],
                    output=used["output"],
                    cost=used["cost"],
                )
            )

    def usage_report(self, since: Any = 0) -> Any:
        """Calls and tokens per stage, the dearest first."""
        cost = func.sum(usage.c.cost)
        with self.db.transaction() as tx:
            return tx.rows(
                select(
                    usage.c.stage,
                    usage.c.model,
                    func.count().label("calls"),
                    func.sum(usage.c.input + usage.c.cache_create + usage.c.cache_read).label(
                        "tokens_in"
                    ),
                    func.sum(usage.c.output).label("tokens_out"),
                    cost.label("cost"),
                )
                .where(usage.c.ts >= since)
                .group_by(usage.c.stage, usage.c.model)
                .order_by(desc(cost))
            )

    def last_seen(self, chat: Any) -> Any:
        with self.db.transaction() as tx:
            return tx.scalar(_LAST_ID, {"chat": chat})

    def add(self, chat: Any, raw: dict[str, Any], my_id: int, status: Any = None) -> Any:
        """Insert one message from list_messages; returns True if it was new."""
        sid, name = sender_of(raw)
        if status is None:
            status = "me" if sid == my_id else "new"
        text = raw.get("text") or ""
        if text == "[empty]":
            text = ""
        ts = datetime.fromisoformat(raw["date"]).timestamp()
        with self.db.transaction() as tx:
            if tx.rows(_MESSAGE_EXISTS, {"chat": chat, "id": raw["id"]}):
                return False
            tx.run(
                _MESSAGE_INSERT,
                {
                    "chat": chat,
                    "id": raw["id"],
                    "sender_id": sid,
                    "sender": name,
                    "ts": ts,
                    "text": text,
                    "media": raw.get("media"),
                    "reply_to": raw.get("reply_to"),
                    "status": status,
                },
            )
            return True

    # ---------- DM copies of group answers (DECISION-018) ----------
    def dm_record(
        self,
        group_chat: Any,
        task_msg: Any,
        asker_id: Any,
        answer_ids: Any,
        dm_ids: Any,
        status: Any,
        error: Any = "",
    ) -> Any:
        """One row per attempt: status 'sent', 'refused' (privacy, blocked, cannot be reached), 'flood', 'error'."""
        with self.db.transaction() as tx:
            res = tx.run(
                insert(dm_out).values(
                    ts=time.time(),
                    group_chat=str(group_chat),
                    task_msg=task_msg,
                    asker_id=asker_id,
                    answer_ids=",".join(map(str, answer_ids or [])),
                    dm_ids=",".join(map(str, dm_ids or [])),
                    status=status,
                    error=(error or "")[:300],
                )
            )
            return res.inserted_primary_key[0]

    def dm_delivered(self, group_chat: Any, task_msg: Any, asker_id: Any) -> Any:
        """True when this task already reached this person (a repeated run must not send it twice)."""
        with self.db.transaction() as tx:
            return bool(
                tx.rows(
                    select(dm_out.c.id).where(
                        dm_out.c.group_chat == str(group_chat),
                        dm_out.c.task_msg == task_msg,
                        dm_out.c.asker_id == asker_id,
                        dm_out.c.status == "sent",
                    )
                )
            )

    def dm_ever(self, user_id: Any) -> Any:
        """True when the service has sent this person a DM copy (their reply 'stop' then means something)."""
        with self.db.transaction() as tx:
            return bool(
                tx.rows(
                    select(dm_out.c.id).where(
                        dm_out.c.asker_id == user_id, dm_out.c.status == "sent"
                    )
                )
            )

    def dm_optout_add(self, user_id: Any, reason: Any, text: Any = "") -> Any:
        with self.db.transaction() as tx:
            tx.run(delete(dm_optout).where(dm_optout.c.user_id == user_id))
            tx.run(
                insert(dm_optout).values(
                    user_id=user_id, ts=time.time(), reason=reason, text=(text or "")[:200]
                )
            )

    def dm_optout_has(self, user_id: Any) -> Any:
        with self.db.transaction() as tx:
            return bool(tx.rows(select(dm_optout.c.user_id).where(dm_optout.c.user_id == user_id)))

    def dm_recent_statuses(self, limit: Any = 10) -> Any:
        with self.db.transaction() as tx:
            return [
                r["status"]
                for r in tx.rows(select(dm_out.c.status).order_by(desc(dm_out.c.id)).limit(limit))
            ]

    def pending_groups(self) -> Any:
        """Every group of pending ('new') messages per (chat, sender), quiet or not: what the service may look at
        while the sender is still settling (pre-triage, exact wake-up)."""
        with self.db.transaction() as tx:
            return _group(tx.rows(self._pending_stmt()))

    def ready_batches(self, settle: float, now: Any = None) -> Any:
        """Pending messages grouped by (chat, sender) whose sender has been quiet for `settle` s."""
        now = now or time.time()
        with self.db.transaction() as tx:
            groups = _group(tx.rows(self._pending_stmt()))
        return [g for g in groups if now - max(r["ts"] for r in g) >= settle]

    @staticmethod
    def _pending_stmt() -> Any:
        return (
            select(messages)
            .where(messages.c.status == "new")
            .order_by(messages.c.chat, messages.c.sender_id, messages.c.id)
        )

    # ---------- what the service itself posted (for .fix, .undo, .send) ----------
    def record_sent(
        self,
        chat: Any,
        msg_ids: Any,
        kind: Any,
        origin_chat: Any,
        target_id: Any,
        batch_ids: Any,
        text: Any,
        figure: Any = None,
    ) -> Any:
        """kind 'reply': an answer in a group; 'draft': a draft in Saved Messages."""
        msg_ids = [i for i in msg_ids if isinstance(i, int)]
        with self.db.transaction() as tx:
            for i in msg_ids:  # INSERT OR REPLACE: the row for (chat, msg_id) is replaced
                tx.run(delete(sent).where(sent.c.chat == chat, sent.c.msg_id == i))
                tx.run(
                    insert(sent).values(
                        chat=chat,
                        msg_id=i,
                        first_id=msg_ids[0],
                        kind=kind,
                        origin_chat=origin_chat,
                        target_id=target_id,
                        batch_ids=",".join(map(str, batch_ids)),
                        text=text,
                        figure=str(figure) if figure else None,
                        created=time.time(),
                        deleted=0,
                    )
                )

    def sent(self, chat: Any, msg_id: Any, kind: Any) -> Any:
        """All parts of the posted message that `msg_id` belongs to, or [] if the service did not post it."""
        with self.db.transaction() as tx:
            row = tx.rows(
                select(sent.c.first_id).where(
                    sent.c.chat == chat,
                    sent.c.msg_id == msg_id,
                    sent.c.kind == kind,
                    sent.c.deleted == 0,
                )
            )
            if not row:
                return []
            return tx.rows(
                select(sent)
                .where(
                    sent.c.chat == chat,
                    sent.c.first_id == row[0]["first_id"],
                    sent.c.kind == kind,
                    sent.c.deleted == 0,
                )
                .order_by(sent.c.msg_id)
            )

    def question_request(self, chat: Any, replied: Any) -> Any:
        """The request one of our questions asked about, when `replied` holds that question's id:
        (question id, [request message ids], task id), else None. The person's answer to our question
        is the missing part of that task (icc_kimyo_guruh 2649822, 2026-11-11: the answer was read on its
        own, judged "not a task" and the task was never solved)."""
        want = [int(i) for i in replied if i]
        if not want:
            return None
        with self.db.transaction() as tx:
            rows = tx.rows(
                select(sent.c.msg_id, sent.c.target_id, sent.c.batch_ids)
                .where(sent.c.chat == chat, sent.c.kind == "question", sent.c.msg_id.in_(want))
                .order_by(desc(sent.c.created))
                .limit(1)
            )
        if not rows:
            return None
        row = rows[0]
        asked = _ids(row["batch_ids"])
        return row["msg_id"], sorted({row["target_id"], *asked} - {None}), row["target_id"]

    def question_ids(self, chat: Any) -> Any:
        """Our messages that only asked for a missing part of a task."""
        with self.db.transaction() as tx:
            return {
                r["msg_id"]
                for r in tx.rows(
                    select(sent.c.msg_id).where(sent.c.chat == chat, sent.c.kind == "question")
                )
            }

    def questions_since(self, chat: Any, since: Any) -> Any:
        with self.db.transaction() as tx:
            return tx.scalar(
                select(func.count()).where(
                    sent.c.chat == chat, sent.c.kind == "question", sent.c.created >= since
                )
            )

    def outcomes_since(self, chat: Any, outcome: Any, since: Any) -> Any:
        """How many jobs of `chat` ended with `outcome` since `since` (the hourly cap of assumed answers)."""
        with self.db.transaction() as tx:
            return tx.scalar(
                select(func.count()).where(
                    jobs.c.chat == chat, jobs.c.outcome == outcome, jobs.c.created >= since
                )
            )

    def request_of(self, chat: Any, msg_id: Any) -> Any:
        """The message ids of the request that our posted reply `msg_id` (any part) answered, or []."""
        with self.db.transaction() as tx:
            return _request_of(tx, chat, msg_id)

    def upstream(self, chat: Any, replied: Any, is_image: Any, depth: Any = 5) -> Any:
        """DECISION-019: the first photo or the first of our answers above a reply, at most `depth` messages up
        (the direct reply is level 1). A member's text between the question and the task cut the chain: 105924 ->
        "Shuni" -> our answer (fizika_masalayechim, 2026-11-24). A chain that already starts at a photo or at our
        answer is left as it was. Returns the ids found, each chain at most one."""
        found = []
        with self.db.transaction() as tx:
            for start in dict.fromkeys(i for i in replied if i):
                at, seen = start, set()
                for level in range(1, depth + 1):
                    if not at or at in seen:
                        break
                    seen.add(at)
                    rows = tx.rows(
                        select(messages.c.media, messages.c.reply_to).where(
                            messages.c.chat == chat, messages.c.id == at
                        )
                    )
                    row = rows[0] if rows else None
                    if _request_of(tx, chat, at) or (row is not None and is_image(row["media"])):
                        if level > 1 and at not in found:
                            found.append(at)
                        break
                    at = row["reply_to"] if row is not None else None
        return found

    def thread_of(self, chat: Any, replied: Any) -> Any:
        """Follow replies back through our answers: (ids of every request in the chain, how many of our
        answers it holds). "3-qatorda xato" under a correction that answered "2-qatorda xato" under the
        first answer leads back to the task photo itself (Milliy_Sertifikat_BMBA 1014638)."""
        requests: list[Any] = []
        answers = 0
        seen: set[Any] = set()
        todo = [t for t in replied if t]
        with self.db.transaction() as tx:
            while todo and len(seen) < 30:
                t = todo.pop()
                if t in seen:
                    continue
                seen.add(t)
                asked = _request_of(tx, chat, t)
                if not asked:
                    continue
                answers += 1
                for i in asked:
                    if i not in requests:
                        requests.append(i)
                    rows = tx.rows(
                        select(messages.c.reply_to).where(
                            messages.c.chat == chat, messages.c.id == i
                        )
                    )
                    if rows and rows[0]["reply_to"]:
                        todo.append(rows[0]["reply_to"])
        return requests, answers

    def replies_about(self, chat: Any, msg_ids: Any) -> Any:
        """Texts of the answers still posted in `chat` whose request included any of `msg_ids`.
        An answer counts as gone when its first part was deleted."""
        want = {int(i) for i in msg_ids}
        with self.db.transaction() as tx:
            rows = tx.rows(
                select(sent.c.batch_ids, sent.c.target_id, sent.c.text)
                .where(
                    sent.c.chat == chat,
                    sent.c.kind == "reply",
                    sent.c.deleted == 0,
                    sent.c.msg_id == sent.c.first_id,
                )
                .order_by(sent.c.first_id)
            )
        out = []
        for r in rows:
            if (set(_ids(r["batch_ids"])) | {r["target_id"]}) & want:
                out.append(r["text"])
        return out

    def group_answers_for(self, sender_id: Any, since: Any, limit: Any = 2) -> Any:
        """The answers still posted in a group to this person's own tasks since `since`, newest first:
        [(group chat, task message id, answer text, posted at)]. A private-chat question such as "is it
        (20+16)/10000?" is usually about the task just answered in a group (owner decision of 2026-11-10,
        8860264905: the service asked her to send the task again instead)."""
        with self.db.transaction() as tx:
            rows = tx.rows(
                select(sent.c.origin_chat, sent.c.target_id, sent.c.text, sent.c.created)
                .select_from(
                    sent.join(
                        messages,
                        and_(
                            messages.c.chat == sent.c.origin_chat, messages.c.id == sent.c.target_id
                        ),
                    )
                )
                .where(
                    sent.c.kind == "reply",
                    sent.c.chat == sent.c.origin_chat,
                    sent.c.deleted == 0,
                    sent.c.msg_id == sent.c.first_id,
                    messages.c.sender_id == sender_id,
                    sent.c.created >= since,
                    sent.c.text.is_not(None),
                    sent.c.text != "",
                )
                .order_by(desc(sent.c.created))
            )
        out, seen = [], set()
        for r in rows:
            if r["origin_chat"].lstrip("-").isdigit() or (r["origin_chat"], r["target_id"]) in seen:
                continue  # a private chat is not a group; one task once
            seen.add((r["origin_chat"], r["target_id"]))
            out.append((r["origin_chat"], r["target_id"], r["text"], r["created"]))
        return out[:limit]

    def mark_deleted(self, chat: Any, msg_id: Any) -> Any:
        with self.db.transaction() as tx:
            tx.run(
                update(sent).where(sent.c.chat == chat, sent.c.msg_id == msg_id).values(deleted=1)
            )

    def reply_msg_ids(self, chat: Any) -> Any:
        """Ids of every message the service posted as a reply in `chat`."""
        with self.db.transaction() as tx:
            return {
                r["msg_id"]
                for r in tx.rows(
                    select(sent.c.msg_id).where(sent.c.chat == chat, sent.c.kind == "reply")
                )
            }

    def recent_replies(self, chat: Any, limit: Any = 60) -> Any:
        """Newest first: (first part id, request id, text) of the answers posted as a whole, not deleted."""
        with self.db.transaction() as tx:
            return [
                (r["first_id"], r["target_id"], r["text"])
                for r in tx.rows(
                    select(sent.c.first_id, sent.c.target_id, sent.c.text)
                    .where(
                        sent.c.chat == chat,
                        sent.c.kind == "reply",
                        sent.c.msg_id == sent.c.first_id,
                        sent.c.deleted == 0,
                    )
                    .order_by(desc(sent.c.created))
                    .limit(limit)
                )
            ]

    def reply_to_of(self, chat: Any, msg_id: Any) -> Any:
        with self.db.transaction() as tx:
            rows = tx.rows(
                select(messages.c.reply_to).where(messages.c.chat == chat, messages.c.id == msg_id)
            )
        return rows[0]["reply_to"] if rows else None

    def replies_to_messages(self, chat: Any, ids: Any, not_sender: Any) -> Any:
        """(media, text) of the messages in `chat` that reply to one of `ids`, sent by someone but `not_sender`."""
        with self.db.transaction() as tx:
            return tx.rows(
                select(messages.c.media, messages.c.text).where(
                    messages.c.chat == chat,
                    messages.c.sender_id != not_sender,
                    messages.c.reply_to.in_(list(ids)),
                )
            )

    def stale_msg_ids(self, chat: Any) -> Any:
        """Message ids of every job of `chat` that ended 'stale'."""
        with self.db.transaction() as tx:
            return [
                i
                for r in tx.rows(
                    select(jobs.c.msg_ids).where(jobs.c.chat == chat, jobs.c.outcome == "stale")
                )
                for i in _ids(r["msg_ids"])
            ]

    def last_outcome(self, chat: Any, msg_ids: Any = None) -> Any:
        """Outcome of the newest job of `chat` (for the same message ids when given), or None."""
        stmt = select(jobs.c.outcome).where(jobs.c.chat == chat)
        if msg_ids is not None:
            stmt = stmt.where(jobs.c.msg_ids == msg_ids)
        with self.db.transaction() as tx:
            return tx.scalar(stmt.order_by(desc(jobs.c.job)).limit(1))

    def reply_ids_for_targets(self, chat: Any, target_ids: Any) -> Any:
        """Ids of the replies the service posted to these request ids in `chat`."""
        with self.db.transaction() as tx:
            return [
                r["msg_id"]
                for r in tx.rows(
                    select(sent.c.msg_id).where(
                        sent.c.chat == chat,
                        sent.c.kind == "reply",
                        sent.c.target_id.in_(list(target_ids)),
                    )
                )
            ]

    def owner_last_ts(self, chat: Any) -> Any:
        """Time of the owner's newest own message in `chat` (not the service's answers)."""
        with self.db.transaction() as tx:
            return tx.scalar(
                select(func.max(messages.c.ts)).where(
                    messages.c.chat == chat,
                    messages.c.status == "me",
                    messages.c.id.not_in(select(sent.c.msg_id).where(sent.c.chat == chat)),
                )
            )

    # ---------- numbers for .status, .list, .stats ----------
    def jobs_since(self, ts: Any) -> Any:
        with self.db.transaction() as tx:
            return tx.rows(select(jobs).where(jobs.c.created >= ts).order_by(jobs.c.created))

    def last_job(self) -> Any:
        with self.db.transaction() as tx:
            return tx.scalar(select(func.max(jobs.c.created)))

    def last_activity(self, chat: Any) -> Any:
        with self.db.transaction() as tx:
            return tx.scalar(select(func.max(messages.c.ts)).where(messages.c.chat == chat))

    def pending_count(self) -> Any:
        with self.db.transaction() as tx:
            return tx.scalar(select(func.count()).where(messages.c.status == "new"))

    def message_time(self, chat: Any, msg_ids: Any) -> Any:
        last = (msg_ids or "").split(",")[-1]
        if not last:
            return None
        with self.db.transaction() as tx:
            rows = tx.rows(
                select(messages.c.ts).where(messages.c.chat == chat, messages.c.id == last)
            )
        return rows[0]["ts"] if rows else None

    def sender_name(self, sender_id: Any) -> Any:
        with self.db.transaction() as tx:
            rows = tx.rows(
                select(messages.c.sender)
                .where(messages.c.sender_id == sender_id)
                .order_by(desc(messages.c.id))
                .limit(1)
            )
        return rows[0]["sender"] if rows else None

    def find_sender(self, who: Any) -> Any:
        """(id, name) of someone seen in a watched group, by @username or numeric id."""
        with self.db.transaction() as tx:
            if who.lstrip("-").isdigit():
                rows = tx.rows(
                    select(messages.c.sender_id, messages.c.sender)
                    .where(messages.c.sender_id == int(who))
                    .order_by(desc(messages.c.id))
                    .limit(1)
                )
                return (int(who), rows[0]["sender"] if rows else who)
            rows = tx.rows(
                select(messages.c.sender_id, messages.c.sender)
                .where(
                    func.lower(messages.c.sender).like(f"%(@{who.lower()})%"),
                    messages.c.sender_id != 0,
                )
                .order_by(desc(messages.c.id))
                .limit(1)
            )
        return (rows[0]["sender_id"], rows[0]["sender"]) if rows else None

    def commands(self) -> Any:
        with self.db.transaction() as tx:
            return tx.rows(
                select(messages)
                .where(messages.c.status == "cmd")
                .order_by(messages.c.chat, messages.c.id)
            )

    def rows(self, chat: Any, ids: Any) -> Any:
        with self.db.transaction() as tx:
            return tx.rows(
                select(messages)
                .where(messages.c.chat == chat, messages.c.id.in_(list(ids)))
                .order_by(messages.c.id)
            )

    def update(self, chat: Any, msg_id: Any, **fields: Any) -> Any:
        assert set(fields) <= {"status", "media"}
        with self.db.transaction() as tx:
            tx.run(
                update(messages)
                .where(messages.c.chat == chat, messages.c.id == msg_id)
                .values(**fields)
            )

    def context(self, chat: Any, before_id: Any, limit: Any) -> Any:
        with self.db.transaction() as tx:
            rows = tx.rows(
                select(messages)
                .where(messages.c.chat == chat, messages.c.id < before_id)
                .order_by(desc(messages.c.id))
                .limit(limit)
            )
        return rows[::-1]

    def answered_by_me(self, chat: Any, ids: Any) -> Any:
        """True when the owner's account already replied with an answer."""
        return bool(self.answered_ids(chat, ids))

    def answered_ids(self, chat: Any, ids: Any) -> set[int]:
        """Those of `ids` the owner's account replied to with an answer, at any time (also after them). A
        reaction such as "😒" or "❓" (no letter, no digit, no media) is not an answer
        (Milliy_Sertifikat_BMBA 1014638, 2026-11-09), nor is our question about the task. A reply the service
        sent is one whatever its stored text: a rich message is stored without text (kimyodan_masalalar_guruh
        2645781, 2026-12-08)."""
        if not ids:
            return set()
        ours = messages.c.id.in_(
            select(sent.c.msg_id).where(sent.c.chat == chat, sent.c.kind == "reply")
        )
        with self.db.transaction() as tx:
            rows = tx.rows(
                select(
                    messages.c.reply_to,
                    messages.c.text,
                    messages.c.media,
                    ours.label("ours"),
                ).where(
                    messages.c.chat == chat,
                    messages.c.status == "me",
                    messages.c.reply_to.in_(list(ids)),
                    messages.c.id.not_in(
                        select(sent.c.msg_id).where(sent.c.chat == chat, sent.c.kind == "question")
                    ),
                )
            )
        return {
            r["reply_to"]
            for r in rows
            if r["ours"] or r["media"] or any(c.isalnum() for c in (r["text"] or ""))
        }

    def finish(
        self, chat: Any, sender_id: Any, ids: Any, outcome: Any, detail: Any = "", answer: Any = ""
    ) -> Any:
        with self.db.transaction() as tx:  # status and job row change together
            tx.run(
                update(messages)
                .where(messages.c.chat == chat, messages.c.id.in_(list(ids)))
                .values(status="done")
            )
            tx.run(
                insert(jobs).values(
                    chat=chat,
                    sender_id=sender_id,
                    msg_ids=",".join(map(str, ids)),
                    created=time.time(),
                    outcome=outcome,
                    detail=detail,
                    answer=answer,
                )
            )

    # ---------- health signals and the daily report (health.py) ----------
    def alert_row(self, typ: Any) -> Any:
        with self.db.transaction() as tx:
            rows = tx.tuples(
                select(
                    health_alerts.c.first_seen, health_alerts.c.last_sent, health_alerts.c.state
                ).where(health_alerts.c.type == typ)
            )
        return rows[0] if rows else None

    def alert_state(self, typ: Any) -> Any:
        with self.db.transaction() as tx:
            return tx.scalar(select(health_alerts.c.state).where(health_alerts.c.type == typ))

    def alert_put(self, typ: Any, row: Any) -> Any:
        """Store (first_seen, last_sent, state) for an alert type (INSERT OR REPLACE)."""
        with self.db.transaction() as tx:
            tx.run(delete(health_alerts).where(health_alerts.c.type == typ))
            tx.run(
                insert(health_alerts).values(
                    type=typ, first_seen=row[0], last_sent=row[1], state=row[2]
                )
            )

    def cost_between(self, start: Any, end: Any) -> Any:
        with self.db.transaction() as tx:
            return tx.scalar(
                select(func.coalesce(func.sum(usage.c.cost), 0)).where(
                    usage.c.ts >= start, usage.c.ts < end
                )
            )

    def replies_between(self, start: Any, end: Any, drafts_chat: Any = "me") -> Any:
        """Answers posted in groups: one per first_id, as tgsolver/stats.py counts them."""
        groups = (
            select(sent.c.chat)
            .where(sent.c.kind == "reply", sent.c.chat != drafts_chat)
            .group_by(sent.c.chat, sent.c.first_id)
            .having(and_(func.min(sent.c.created) >= start, func.min(sent.c.created) < end))
            .subquery()
        )
        with self.db.transaction() as tx:
            return tx.scalar(select(func.count()).select_from(groups))

    def history_start(self) -> Any:
        """When the service first recorded anything: the oldest job or posted message."""
        with self.db.transaction() as tx:
            vals = [
                tx.scalar(select(func.min(jobs.c.created))),
                tx.scalar(select(func.min(sent.c.created))),
            ]
        vals = [v for v in vals if v]
        return min(vals) if vals else None

    def outcome_counts(self, start: Any, end: Any) -> Any:
        """(outcome, count) of the jobs of a day, the most frequent first."""
        n = func.count()
        with self.db.transaction() as tx:
            return tx.tuples(
                select(jobs.c.outcome, n)
                .where(jobs.c.created >= start, jobs.c.created < end)
                .group_by(jobs.c.outcome)
                .order_by(desc(n), jobs.c.outcome)
            )

    def answer_rows(self, drafts_chat: Any, start: Any, end: Any) -> Any:
        """(chat, deleted) of each posted answer of a day, one per first_id, outside the drafts chat."""
        with self.db.transaction() as tx:
            return tx.tuples(
                select(sent.c.chat, func.max(sent.c.deleted))
                .where(sent.c.kind == "reply", sent.c.chat != drafts_chat)
                .group_by(sent.c.chat, sent.c.first_id)
                .having(and_(func.min(sent.c.created) >= start, func.min(sent.c.created) < end))
            )

    def question_count(self, start: Any, end: Any) -> Any:
        with self.db.transaction() as tx:
            return tx.scalar(
                select(func.count()).where(
                    sent.c.kind == "question", sent.c.created >= start, sent.c.created < end
                )
            )

    def usage_stages(self, start: Any, end: Any) -> Any:
        """(stage, calls, cost) of a day, the dearest first."""
        n, cost = func.count(), func.coalesce(func.sum(usage.c.cost), 0)
        with self.db.transaction() as tx:
            return tx.tuples(
                select(usage.c.stage, n, cost)
                .where(usage.c.ts >= start, usage.c.ts < end)
                .group_by(usage.c.stage)
                .order_by(desc(func.sum(usage.c.cost)))
            )

    def jobs_per_chat(self, start: Any, end: Any) -> Any:
        with self.db.transaction() as tx:
            return tx.tuples(
                select(jobs.c.chat, func.count())
                .where(
                    jobs.c.created >= start,
                    jobs.c.created < end,
                    jobs.c.outcome != "ignored",
                )
                .group_by(jobs.c.chat)
            )

    def usage_cost_per_chat(self, start: Any, end: Any) -> Any:
        with self.db.transaction() as tx:
            return tx.tuples(
                select(usage.c.chat, func.sum(usage.c.cost))
                .where(usage.c.ts >= start, usage.c.ts < end)
                .group_by(usage.c.chat)
            )

    # ---------- reads for the reports and measurements (tools/) ----------
    def jobs_between(self, start: Any, end: Any) -> Any:
        """(outcome, detail, chat) of the jobs created in [start, end]."""
        with self.db.transaction() as tx:
            return tx.tuples(
                select(jobs.c.outcome, jobs.c.detail, jobs.c.chat).where(
                    jobs.c.created >= start, jobs.c.created <= end
                )
            )

    def jobs_with_outcomes(self, outcomes: Any) -> Any:
        """Every job whose outcome is one of `outcomes`, oldest first."""
        with self.db.transaction() as tx:
            return tx.rows(
                select(jobs).where(jobs.c.outcome.in_(list(outcomes))).order_by(jobs.c.job)
            )

    def reply_rows_between(self, start: Any, end: Any) -> Any:
        """(chat, text, figure) of the replies the service posted in [start, end]."""
        with self.db.transaction() as tx:
            return tx.tuples(
                select(sent.c.chat, sent.c.text, sent.c.figure).where(
                    sent.c.kind == "reply", sent.c.created >= start, sent.c.created <= end
                )
            )

    def usage_by_model_stage(self, start: Any, end: Any) -> Any:
        """(model, stage, calls, cost) of the usage recorded in [start, end]."""
        with self.db.transaction() as tx:
            return tx.tuples(
                select(
                    usage.c.model,
                    usage.c.stage,
                    func.count(),
                    func.sum(usage.c.cost),
                )
                .where(usage.c.ts >= start, usage.c.ts <= end)
                .group_by(usage.c.model, usage.c.stage)
            )

    def all_messages(self) -> Any:
        """(chat, id, ts, media) of every message."""
        with self.db.transaction() as tx:
            return tx.tuples(
                select(messages.c.chat, messages.c.id, messages.c.ts, messages.c.media)
            )

    def usage_rows(self) -> Any:
        """(ts, chat, msg_id, stage, model) of every usage record, oldest first."""
        with self.db.transaction() as tx:
            return tx.tuples(
                select(
                    usage.c.ts, usage.c.chat, usage.c.msg_id, usage.c.stage, usage.c.model
                ).order_by(usage.c.ts)
            )

    def reply_rows(self) -> Any:
        """(chat, origin_chat, batch_ids, target_id, created) of every posted reply."""
        with self.db.transaction() as tx:
            return tx.tuples(
                select(
                    sent.c.chat,
                    sent.c.origin_chat,
                    sent.c.batch_ids,
                    sent.c.target_id,
                    sent.c.created,
                ).where(sent.c.kind == "reply")
            )

    def reply_texts(self, chat: Any, before: Any = None) -> Any:
        """Posted answers of `chat` (one per request part, not deleted, created by `before` when given):
        dicts with batch_ids, target_id, text, created; oldest first."""
        stmt = (
            select(sent.c.batch_ids, sent.c.target_id, sent.c.text, sent.c.created)
            .where(
                sent.c.chat == chat,
                sent.c.kind == "reply",
                sent.c.deleted == 0,
                sent.c.msg_id == sent.c.first_id,
            )
            .order_by(sent.c.first_id)
        )
        if before is not None:
            stmt = stmt.where(sent.c.created <= before)
        with self.db.transaction() as tx:
            return tx.rows(stmt)
