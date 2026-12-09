"""The data folder keeps the file names the bot reads its state from.

A renamed file opens as an empty database: the scheduler would forget every pending
retry without any error. These tests pin the names and read a retry queue written with
the schema of master.
"""

import sqlite3
import time
from pathlib import Path

from wiring import Base

# the CREATE statements of master's retry queue (recorded from master's database)
MASTER_RETRY_SCHEMA = [
    "CREATE TABLE retry_queue (\n\tchat VARCHAR(255) NOT NULL, \n\tlast_msg_id INTEGER NOT NULL, \n"
    "\tkind VARCHAR(64) DEFAULT 'batch' NOT NULL, \n\tfirst_failed FLOAT, \n\tattempts INTEGER, \n"
    "\tnext_attempt FLOAT, \n\tlast_error_class TEXT, \n\tstatus VARCHAR(32), \n"
    "\tlast_error TEXT, \n\tsummarized INTEGER DEFAULT '0', \n"
    "\tPRIMARY KEY (chat, last_msg_id, kind)\n)",
    "CREATE INDEX retry_queue_status ON retry_queue (status, next_attempt)",
    "CREATE TABLE retry_meta (\n\tk VARCHAR(255) NOT NULL, \n\tv FLOAT, \n\tPRIMARY KEY (k)\n)",
]

INSERT_PENDING = (
    "INSERT INTO retry_queue (chat, last_msg_id, kind, first_failed, attempts, next_attempt, "
    "last_error_class, status, last_error, summarized) VALUES (?,?,?,?,?,?,?,?,?,?)"
)


class DataFileNames(Base):
    def test_the_retry_queue_is_read_from_retry_db(self) -> None:
        self.svc.retry_status("g1", 5)  # opens the retry queue for one operation
        names = {p.name for p in Path(self.tmp).iterdir()}
        if "retry.db" not in names:
            raise AssertionError(
                f"the retry queue is not in retry.db; the folder has {sorted(names)}"
            )

    def test_the_state_is_read_from_state_db(self) -> None:
        if not (Path(self.tmp) / "state.db").is_file():
            raise AssertionError("state.db is missing from the data folder")


class MasterRetryQueue(Base):
    def test_a_pending_retry_written_by_master_is_found(self) -> None:
        path = Path(self.tmp) / "retry.db"
        con = sqlite3.connect(path)
        for stmt in MASTER_RETRY_SCHEMA:
            con.execute(stmt)
        now = time.time()
        con.execute(
            INSERT_PENDING,
            ("g1", 5, "batch", now - 10, 1, now + 60, "infra", "pending", "boom", 0),
        )
        con.commit()
        con.close()
        got = self.svc.retry_status("g1", 5)
        if got != "pending":
            raise AssertionError(f"the pending retry of master was not found: {got!r}")
