"""SQLite state: every seen message, and one job row per processed request."""
import re
import sqlite3
import time
from datetime import datetime

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
  chat TEXT, id INTEGER, sender_id INTEGER, sender TEXT, ts REAL, text TEXT,
  media TEXT, reply_to INTEGER, status TEXT, PRIMARY KEY (chat, id));
CREATE TABLE IF NOT EXISTS jobs (
  job INTEGER PRIMARY KEY AUTOINCREMENT, chat TEXT, sender_id INTEGER, msg_ids TEXT,
  created REAL, outcome TEXT, detail TEXT, answer TEXT);
"""

SENDER_ID = re.compile(r"\[id=(-?\d+)\]\s*$")


def parse_sender(sender: str):
    """'Name (@user) [id=123]' -> (123, 'Name (@user)')."""
    m = SENDER_ID.search(sender or "")
    if not m:
        return 0, (sender or "").strip()
    return int(m.group(1)), sender[:m.start()].strip()


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def last_seen(self, chat):
        row = self.db.execute("SELECT MAX(id) m FROM messages WHERE chat=?", (chat,)).fetchone()
        return row["m"]

    def add(self, chat, raw: dict, my_id: int, status=None):
        """Insert one message from list_messages; returns True if it was new."""
        sid, name = parse_sender(raw.get("sender", ""))
        if status is None:
            status = "me" if sid == my_id else "new"
        text = raw.get("text") or ""
        if text == "[empty]":
            text = ""
        ts = datetime.fromisoformat(raw["date"]).timestamp()
        cur = self.db.execute(
            "INSERT OR IGNORE INTO messages VALUES (?,?,?,?,?,?,?,?,?)",
            (chat, raw["id"], sid, name, ts, text, raw.get("media"), raw.get("reply_to"), status))
        self.db.commit()
        return cur.rowcount == 1

    def ready_batches(self, settle: float, now=None):
        """Pending messages grouped by (chat, sender) whose sender has been quiet for `settle` s."""
        now = now or time.time()
        rows = self.db.execute(
            "SELECT * FROM messages WHERE status='new' ORDER BY chat, sender_id, id").fetchall()
        groups = {}
        for r in rows:
            groups.setdefault((r["chat"], r["sender_id"]), []).append(r)
        return [g for g in groups.values() if now - max(r["ts"] for r in g) >= settle]

    def commands(self):
        return self.db.execute("SELECT * FROM messages WHERE status='cmd' ORDER BY chat, id").fetchall()

    def rows(self, chat, ids):
        q = ",".join("?" * len(ids))
        return self.db.execute(
            f"SELECT * FROM messages WHERE chat=? AND id IN ({q}) ORDER BY id", (chat, *ids)).fetchall()

    def update(self, chat, msg_id, **fields):
        assert set(fields) <= {"status", "media"}
        sets = ", ".join(f"{k}=?" for k in fields)
        self.db.execute(f"UPDATE messages SET {sets} WHERE chat=? AND id=?", (*fields.values(), chat, msg_id))
        self.db.commit()

    def context(self, chat, before_id, limit):
        rows = self.db.execute(
            "SELECT * FROM messages WHERE chat=? AND id<? ORDER BY id DESC LIMIT ?",
            (chat, before_id, limit)).fetchall()
        return rows[::-1]

    def answered_by_me(self, chat, ids):
        q = ",".join("?" * len(ids))
        row = self.db.execute(
            f"SELECT 1 FROM messages WHERE chat=? AND status='me' AND reply_to IN ({q}) LIMIT 1",
            (chat, *ids)).fetchone()
        return row is not None

    def finish(self, chat, sender_id, ids, outcome, detail="", answer=""):
        q = ",".join("?" * len(ids))
        self.db.execute(f"UPDATE messages SET status='done' WHERE chat=? AND id IN ({q})", (chat, *ids))
        self.db.execute(
            "INSERT INTO jobs (chat, sender_id, msg_ids, created, outcome, detail, answer) VALUES (?,?,?,?,?,?,?)",
            (chat, sender_id, ",".join(map(str, ids)), time.time(), outcome, detail, answer))
        self.db.commit()
