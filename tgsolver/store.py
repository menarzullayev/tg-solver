"""SQLite state: every seen message, and one job row per processed request."""

import re
import sqlite3
import threading
import time
from datetime import datetime
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
  chat TEXT, id INTEGER, sender_id INTEGER, sender TEXT, ts REAL, text TEXT,
  media TEXT, reply_to INTEGER, status TEXT, PRIMARY KEY (chat, id));
CREATE TABLE IF NOT EXISTS sent (
  chat TEXT, msg_id INTEGER, first_id INTEGER, kind TEXT, origin_chat TEXT, target_id INTEGER,
  batch_ids TEXT, text TEXT, figure TEXT, created REAL, deleted INTEGER DEFAULT 0,
  PRIMARY KEY (chat, msg_id));
CREATE TABLE IF NOT EXISTS jobs (
  job INTEGER PRIMARY KEY AUTOINCREMENT, chat TEXT, sender_id INTEGER, msg_ids TEXT,
  created REAL, outcome TEXT, detail TEXT, answer TEXT);
CREATE TABLE IF NOT EXISTS usage (
  ts REAL, chat TEXT, msg_id INTEGER, stage TEXT, model TEXT, input INTEGER, cache_create INTEGER,
  cache_read INTEGER, output INTEGER, cost REAL);
CREATE TABLE IF NOT EXISTS dm_out (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, group_chat TEXT, task_msg INTEGER, asker_id INTEGER,
  answer_ids TEXT, dm_ids TEXT, status TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS dm_optout (user_id INTEGER PRIMARY KEY, ts REAL, reason TEXT, text TEXT);
"""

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


class _Result:
    """A finished query: rows are read inside the lock, so a cursor is never shared between threads."""

    def __init__(self, cur: Any) -> None:
        self._rows = cur.fetchall() if cur.description else []
        self.rowcount, self.lastrowid, self.description, self._i = (
            cur.rowcount,
            cur.lastrowid,
            cur.description,
            0,
        )

    def fetchall(self) -> Any:
        rows, self._i = self._rows[self._i :], len(self._rows)
        return rows

    def fetchone(self) -> Any:
        if self._i >= len(self._rows):
            return None
        self._i += 1
        return self._rows[self._i - 1]

    def __iter__(self) -> Any:
        return iter(self.fetchall())


class LockedDB:
    """One sqlite connection used by several worker threads (DECISION-006 T6): every statement runs under one
    lock and its rows are fetched before the lock is released. Same surface the service uses on `Store.db`:
    execute, executescript, commit, close, row_factory."""

    def __init__(self, path: Any) -> None:
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self.conn.row_factory = sqlite3.Row

    def execute(self, sql: Any, params: Any = ()) -> Any:
        with self.lock:
            return _Result(self.conn.execute(sql, params))

    def executescript(self, script: Any) -> Any:
        with self.lock:
            return self.conn.executescript(script)

    def commit(self) -> Any:
        with self.lock:
            self.conn.commit()

    def close(self) -> Any:
        with self.lock:
            self.conn.close()

    def __getattr__(self, name: str) -> Any:  # row_factory and the like
        return getattr(self.conn, name)


class Store:
    def __init__(self, path: Any) -> None:
        self.db = LockedDB(path)
        self.db.executescript(SCHEMA)

    def add_usage(
        self, chat: Any, msg_id: Any, stage: Any, model: Any, used: Any, now: Any = None
    ) -> Any:
        self.db.execute(
            "INSERT INTO usage VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                now or time.time(),
                chat,
                msg_id,
                stage,
                model,
                used["input"],
                used["cache_create"],
                used["cache_read"],
                used["output"],
                used["cost"],
            ),
        )
        self.db.commit()

    def usage_report(self, since: Any = 0) -> Any:
        """Calls and tokens per stage, the dearest first."""
        return self.db.execute(
            "SELECT stage, model, COUNT(*) calls, SUM(input + cache_create + cache_read) tokens_in, SUM(output) tokens_out, "
            "SUM(cost) cost FROM usage WHERE ts >= ? GROUP BY stage, model ORDER BY cost DESC",
            (since,),
        ).fetchall()

    def last_seen(self, chat: Any) -> Any:
        row = self.db.execute("SELECT MAX(id) m FROM messages WHERE chat=?", (chat,)).fetchone()
        return row["m"]

    def add(self, chat: Any, raw: dict[str, Any], my_id: int, status: Any = None) -> Any:
        """Insert one message from list_messages; returns True if it was new."""
        sid, name = sender_of(raw)
        if status is None:
            status = "me" if sid == my_id else "new"
        text = raw.get("text") or ""
        if text == "[empty]":
            text = ""
        ts = datetime.fromisoformat(raw["date"]).timestamp()
        cur = self.db.execute(
            "INSERT OR IGNORE INTO messages VALUES (?,?,?,?,?,?,?,?,?)",
            (chat, raw["id"], sid, name, ts, text, raw.get("media"), raw.get("reply_to"), status),
        )
        self.db.commit()
        return cur.rowcount == 1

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
        with self.db.lock:
            cur = self.db.execute(
                "INSERT INTO dm_out (ts, group_chat, task_msg, asker_id, answer_ids, dm_ids, status, error) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (
                    time.time(),
                    str(group_chat),
                    task_msg,
                    asker_id,
                    ",".join(map(str, answer_ids or [])),
                    ",".join(map(str, dm_ids or [])),
                    status,
                    (error or "")[:300],
                ),
            )
            self.db.commit()
            return cur.lastrowid

    def dm_delivered(self, group_chat: Any, task_msg: Any, asker_id: Any) -> Any:
        """True when this task already reached this person (a repeated run must not send it twice)."""
        return (
            self.db.execute(
                "SELECT 1 FROM dm_out WHERE group_chat=? AND task_msg=? AND asker_id=? AND status='sent'",
                (str(group_chat), task_msg, asker_id),
            ).fetchone()
            is not None
        )

    def dm_ever(self, user_id: Any) -> Any:
        """True when the service has sent this person a DM copy (their reply 'stop' then means something)."""
        return (
            self.db.execute(
                "SELECT 1 FROM dm_out WHERE asker_id=? AND status='sent'", (user_id,)
            ).fetchone()
            is not None
        )

    def dm_optout_add(self, user_id: Any, reason: Any, text: Any = "") -> Any:
        with self.db.lock:
            self.db.execute(
                "INSERT OR REPLACE INTO dm_optout (user_id, ts, reason, text) VALUES (?,?,?,?)",
                (user_id, time.time(), reason, (text or "")[:200]),
            )
            self.db.commit()

    def dm_optout_has(self, user_id: Any) -> Any:
        return (
            self.db.execute("SELECT 1 FROM dm_optout WHERE user_id=?", (user_id,)).fetchone()
            is not None
        )

    def dm_recent_statuses(self, limit: Any = 10) -> Any:
        return [
            r[0]
            for r in self.db.execute(
                "SELECT status FROM dm_out ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        ]

    def pending_groups(self) -> Any:
        """Every group of pending ('new') messages per (chat, sender), quiet or not: what the service may look at
        while the sender is still settling (pre-triage, exact wake-up)."""
        rows = self.db.execute(
            "SELECT * FROM messages WHERE status='new' ORDER BY chat, sender_id, id"
        ).fetchall()
        groups: dict[Any, Any] = {}
        for r in rows:
            groups.setdefault((r["chat"], r["sender_id"]), []).append(r)
        return list(groups.values())

    def ready_batches(self, settle: float, now: Any = None) -> Any:
        """Pending messages grouped by (chat, sender) whose sender has been quiet for `settle` s."""
        now = now or time.time()
        rows = self.db.execute(
            "SELECT * FROM messages WHERE status='new' ORDER BY chat, sender_id, id"
        ).fetchall()
        groups: dict[Any, Any] = {}
        for r in rows:
            groups.setdefault((r["chat"], r["sender_id"]), []).append(r)
        return [g for g in groups.values() if now - max(r["ts"] for r in g) >= settle]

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
        with self.db.lock:
            for i in msg_ids:
                self.db.execute(
                    "INSERT OR REPLACE INTO sent VALUES (?,?,?,?,?,?,?,?,?,?,0)",
                    (
                        chat,
                        i,
                        msg_ids[0],
                        kind,
                        origin_chat,
                        target_id,
                        ",".join(map(str, batch_ids)),
                        text,
                        str(figure) if figure else None,
                        time.time(),
                    ),
                )
            self.db.commit()

    def sent(self, chat: Any, msg_id: Any, kind: Any) -> Any:
        """All parts of the posted message that `msg_id` belongs to, or [] if the service did not post it."""
        row = self.db.execute(
            "SELECT first_id FROM sent WHERE chat=? AND msg_id=? AND kind=? AND deleted=0",
            (chat, msg_id, kind),
        ).fetchone()
        if row is None:
            return []
        return self.db.execute(
            "SELECT * FROM sent WHERE chat=? AND first_id=? AND kind=? AND deleted=0 ORDER BY msg_id",
            (chat, row["first_id"], kind),
        ).fetchall()

    def question_request(self, chat: Any, replied: Any) -> Any:
        """The request one of our questions asked about, when `replied` holds that question's id:
        (question id, [request message ids], task id), else None. The person's answer to our question
        is the missing part of that task (icc_kimyo_guruh 2649822, 2026-11-11: the answer was read on its
        own, judged "not a task" and the task was never solved)."""
        want = [int(i) for i in replied if i]
        if not want:
            return None
        row = self.db.execute(
            f"SELECT msg_id, target_id, batch_ids FROM sent WHERE chat=? AND kind='question' AND msg_id IN "
            f"({','.join('?' * len(want))}) ORDER BY created DESC LIMIT 1",
            (chat, *want),
        ).fetchone()
        if row is None:
            return None
        asked = [int(i) for i in (row["batch_ids"] or "").split(",") if i.strip().isdigit()]
        return row["msg_id"], sorted({row["target_id"], *asked} - {None}), row["target_id"]

    def question_ids(self, chat: Any) -> Any:
        """Our messages that only asked for a missing part of a task."""
        return {
            r[0]
            for r in self.db.execute(
                "SELECT msg_id FROM sent WHERE chat=? AND kind='question'", (chat,)
            )
        }

    def questions_since(self, chat: Any, since: Any) -> Any:
        return self.db.execute(
            "SELECT count(*) FROM sent WHERE chat=? AND kind='question' AND created>=?",
            (chat, since),
        ).fetchone()[0]

    def outcomes_since(self, chat: Any, outcome: Any, since: Any) -> Any:
        """How many jobs of `chat` ended with `outcome` since `since` (the hourly cap of assumed answers)."""
        return self.db.execute(
            "SELECT count(*) FROM jobs WHERE chat=? AND outcome=? AND created>=?",
            (chat, outcome, since),
        ).fetchone()[0]

    def request_of(self, chat: Any, msg_id: Any) -> Any:
        """The message ids of the request that our posted reply `msg_id` (any part) answered, or []."""
        row = self.db.execute(
            "SELECT target_id, batch_ids FROM sent WHERE chat=? AND msg_id=? AND kind='reply'",
            (chat, msg_id),
        ).fetchone()
        if row is None:
            return []
        asked = [int(i) for i in (row["batch_ids"] or "").split(",") if i.strip().isdigit()]
        return sorted({row["target_id"], *asked} - {None})

    def upstream(self, chat: Any, replied: Any, is_image: Any, depth: Any = 5) -> Any:
        """DECISION-019: the first photo or the first of our answers above a reply, at most `depth` messages up
        (the direct reply is level 1). A member's text between the question and the task cut the chain: 105924 ->
        "Shuni" -> our answer (fizika_masalayechim, 2026-11-24). A chain that already starts at a photo or at our
        answer is left as it was. Returns the ids found, each chain at most one."""
        found = []
        for start in dict.fromkeys(i for i in replied if i):
            at, seen = start, set()
            for level in range(1, depth + 1):
                if not at or at in seen:
                    break
                seen.add(at)
                row = self.db.execute(
                    "SELECT media, reply_to FROM messages WHERE chat=? AND id=?", (chat, at)
                ).fetchone()
                if self.request_of(chat, at) or (row is not None and is_image(row["media"])):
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
        while todo and len(seen) < 30:
            t = todo.pop()
            if t in seen:
                continue
            seen.add(t)
            asked = self.request_of(chat, t)
            if not asked:
                continue
            answers += 1
            for i in asked:
                if i not in requests:
                    requests.append(i)
                row = self.db.execute(
                    "SELECT reply_to FROM messages WHERE chat=? AND id=?", (chat, i)
                ).fetchone()
                if row and row["reply_to"]:
                    todo.append(row["reply_to"])
        return requests, answers

    def replies_about(self, chat: Any, msg_ids: Any) -> Any:
        """Texts of the answers still posted in `chat` whose request included any of `msg_ids`.
        An answer counts as gone when its first part was deleted."""
        want = {int(i) for i in msg_ids}
        out = []
        for r in self.db.execute(
            "SELECT batch_ids, target_id, text FROM sent WHERE chat=? AND kind='reply' "
            "AND deleted=0 AND msg_id=first_id ORDER BY first_id",
            (chat,),
        ):
            asked = {int(i) for i in (r["batch_ids"] or "").split(",") if i.strip().isdigit()}
            if (asked | {r["target_id"]}) & want:
                out.append(r["text"])
        return out

    def group_answers_for(self, sender_id: Any, since: Any, limit: Any = 2) -> Any:
        """The answers still posted in a group to this person's own tasks since `since`, newest first:
        [(group chat, task message id, answer text, posted at)]. A private-chat question such as "is it
        (20+16)/10000?" is usually about the task just answered in a group (owner decision of 2026-11-10,
        8860264905: the service asked her to send the task again instead)."""
        rows = self.db.execute(
            "SELECT s.origin_chat, s.target_id, s.text, s.created FROM sent s JOIN messages m "
            "ON m.chat = s.origin_chat AND m.id = s.target_id "
            "WHERE s.kind = 'reply' AND s.chat = s.origin_chat AND s.deleted = 0 AND s.msg_id = s.first_id "
            "AND m.sender_id = ? AND s.created >= ? AND s.text IS NOT NULL AND s.text != '' "
            "ORDER BY s.created DESC",
            (sender_id, since),
        ).fetchall()
        out, seen = [], set()
        for r in rows:
            if r["origin_chat"].lstrip("-").isdigit() or (r["origin_chat"], r["target_id"]) in seen:
                continue  # a private chat is not a group; one task once
            seen.add((r["origin_chat"], r["target_id"]))
            out.append((r["origin_chat"], r["target_id"], r["text"], r["created"]))
        return out[:limit]

    def mark_deleted(self, chat: Any, msg_id: Any) -> Any:
        self.db.execute("UPDATE sent SET deleted=1 WHERE chat=? AND msg_id=?", (chat, msg_id))
        self.db.commit()

    # ---------- numbers for .status, .list, .stats ----------
    def jobs_since(self, ts: Any) -> Any:
        return self.db.execute(
            "SELECT * FROM jobs WHERE created>=? ORDER BY created", (ts,)
        ).fetchall()

    def last_job(self) -> Any:
        return self.db.execute("SELECT MAX(created) m FROM jobs").fetchone()["m"]

    def last_activity(self, chat: Any) -> Any:
        return self.db.execute("SELECT MAX(ts) m FROM messages WHERE chat=?", (chat,)).fetchone()[
            "m"
        ]

    def pending_count(self) -> Any:
        return self.db.execute("SELECT COUNT(*) n FROM messages WHERE status='new'").fetchone()["n"]

    def message_time(self, chat: Any, msg_ids: Any) -> Any:
        last = (msg_ids or "").split(",")[-1]
        row = (
            self.db.execute(
                "SELECT ts FROM messages WHERE chat=? AND id=?", (chat, last)
            ).fetchone()
            if last
            else None
        )
        return row["ts"] if row else None

    def sender_name(self, sender_id: Any) -> Any:
        row = self.db.execute(
            "SELECT sender FROM messages WHERE sender_id=? ORDER BY id DESC LIMIT 1", (sender_id,)
        ).fetchone()
        return row["sender"] if row else None

    def find_sender(self, who: Any) -> Any:
        """(id, name) of someone seen in a watched group, by @username or numeric id."""
        if who.lstrip("-").isdigit():
            row = self.db.execute(
                "SELECT sender_id, sender FROM messages WHERE sender_id=? ORDER BY id DESC LIMIT 1",
                (int(who),),
            ).fetchone()
            return (int(who), row["sender"] if row else who)
        row = self.db.execute(
            "SELECT sender_id, sender FROM messages WHERE lower(sender) LIKE ? AND sender_id!=0 "
            "ORDER BY id DESC LIMIT 1",
            (f"%(@{who.lower()})%",),
        ).fetchone()
        return (row["sender_id"], row["sender"]) if row else None

    def commands(self) -> Any:
        return self.db.execute(
            "SELECT * FROM messages WHERE status='cmd' ORDER BY chat, id"
        ).fetchall()

    def rows(self, chat: Any, ids: Any) -> Any:
        q = ",".join("?" * len(ids))
        return self.db.execute(
            f"SELECT * FROM messages WHERE chat=? AND id IN ({q}) ORDER BY id", (chat, *ids)
        ).fetchall()

    def update(self, chat: Any, msg_id: Any, **fields: Any) -> Any:
        assert set(fields) <= {"status", "media"}
        sets = ", ".join(f"{k}=?" for k in fields)
        self.db.execute(
            f"UPDATE messages SET {sets} WHERE chat=? AND id=?", (*fields.values(), chat, msg_id)
        )
        self.db.commit()

    def context(self, chat: Any, before_id: Any, limit: Any) -> Any:
        rows = self.db.execute(
            "SELECT * FROM messages WHERE chat=? AND id<? ORDER BY id DESC LIMIT ?",
            (chat, before_id, limit),
        ).fetchall()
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
        q = ",".join("?" * len(ids))
        rows = self.db.execute(
            "SELECT reply_to, text, media, id IN (SELECT msg_id FROM sent WHERE chat=? AND kind='reply') AS ours "
            f"FROM messages WHERE chat=? AND status='me' AND reply_to IN ({q}) "
            "AND id NOT IN (SELECT msg_id FROM sent WHERE chat=? AND kind='question')",
            (chat, chat, *ids, chat),
        ).fetchall()
        return {
            r["reply_to"]
            for r in rows
            if r["ours"] or r["media"] or any(c.isalnum() for c in (r["text"] or ""))
        }

    def finish(
        self, chat: Any, sender_id: Any, ids: Any, outcome: Any, detail: Any = "", answer: Any = ""
    ) -> Any:
        q = ",".join("?" * len(ids))
        with self.db.lock:  # status and job row change together
            self.db.execute(
                f"UPDATE messages SET status='done' WHERE chat=? AND id IN ({q})", (chat, *ids)
            )
            self.db.execute(
                "INSERT INTO jobs (chat, sender_id, msg_ids, created, outcome, detail, answer) VALUES (?,?,?,?,?,?,?)",
                (chat, sender_id, ",".join(map(str, ids)), time.time(), outcome, detail, answer),
            )
            self.db.commit()
