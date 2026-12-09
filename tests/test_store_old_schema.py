"""A state.db written by the pre-SQLAlchemy build (master 91e5282) must open with the current Store.

The DDL below is the SCHEMA of tgsolver/store.py on master 91e5282, copied verbatim: it is the
frozen shape of every live state.db. The rows are written with the stdlib driver on purpose: the
test simulates the old build.
"""

import sqlite3
from pathlib import Path

from tgsolver.modules.storage.infrastructure.store import Store

OLD_SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
  chat TEXT, id INTEGER, sender_id INTEGER, sender TEXT, ts REAL, text TEXT,
  media TEXT, reply_to INTEGER, status TEXT, PRIMARY KEY (chat, id));
CREATE TABLE IF NOT EXISTS sent (
  chat TEXT, msg_id INTEGER, first_id INTEGER, kind TEXT, origin_chat TEXT,
  target_id INTEGER, batch_ids TEXT, text TEXT, figure TEXT, created REAL,
  deleted INTEGER DEFAULT 0, PRIMARY KEY (chat, msg_id));
CREATE TABLE IF NOT EXISTS jobs (
  job INTEGER PRIMARY KEY AUTOINCREMENT, chat TEXT, sender_id INTEGER, msg_ids TEXT,
  created REAL, outcome TEXT, detail TEXT, answer TEXT);
CREATE TABLE IF NOT EXISTS usage (
  ts REAL, chat TEXT, msg_id INTEGER, stage TEXT, model TEXT, input INTEGER,
  cache_create INTEGER, cache_read INTEGER, output INTEGER, cost REAL);
CREATE TABLE IF NOT EXISTS dm_out (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, group_chat TEXT, task_msg INTEGER,
  asker_id INTEGER, answer_ids TEXT, dm_ids TEXT, status TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS dm_optout (user_id INTEGER PRIMARY KEY, ts REAL, reason TEXT, text TEXT);
"""


def _old_db(path: Path) -> None:
    con = sqlite3.connect(path)
    con.executescript(OLD_SCHEMA)
    con.execute(
        "INSERT INTO messages VALUES (?,?,?,?,?,?,?,?,?)",
        ("-1001", 10, 555, "Ali (@ali)", 1000.0, "2+2 nechchi?", None, None, "done"),
    )
    con.execute(
        "INSERT INTO messages VALUES (?,?,?,?,?,?,?,?,?)",
        ("-1001", 11, 555, "Ali (@ali)", 1001.0, "yana", None, 10, "new"),
    )
    con.execute(
        "INSERT INTO sent VALUES (?,?,?,?,?,?,?,?,?,?,0)",
        ("-1001", 20, 20, "reply", "-1001", 10, "10", "4", None, 1002.0),
    )
    con.execute(
        "INSERT INTO jobs (chat, sender_id, msg_ids, created, outcome, detail, answer) "
        "VALUES (?,?,?,?,?,?,?)",
        ("-1001", 555, "10", 1000.0, "replied", "", "4"),
    )
    con.execute(
        "INSERT INTO usage VALUES (?,?,?,?,?,?,?,?,?,?)",
        (1000.0, "-1001", 10, "solve", "m", 10, 0, 0, 5, 0.01),
    )
    con.execute("INSERT INTO dm_optout VALUES (?,?,?,?)", (777, 1000.0, "stop", "stop"))
    con.commit()
    con.close()


def _expect(actual: object, expected: object) -> None:
    if actual != expected:  # explicit raise, not assert: the S101 rule stays unexempted here
        raise AssertionError(f"{actual!r} != {expected!r}")


def test_old_schema_file_opens_and_rows_read_back(tmp_path: Path) -> None:
    db = tmp_path / "state.db"
    _old_db(db)
    store = Store(db)
    try:
        _expect(store.last_seen("-1001"), 11)
        _expect([m["id"] for m in store.rows("-1001", [10, 11])], [10, 11])
        _expect(store.jobs_since(0)[0]["outcome"], "replied")
        _expect(store.sent("-1001", 20, "reply")[0]["text"], "4")
        _expect(bool(store.dm_optout_has(777)), True)
        _expect(store.pending_count(), 1)
        _expect(store.usage_report()[0]["calls"], 1)
    finally:
        store.close()
