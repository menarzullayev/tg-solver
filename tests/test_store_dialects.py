"""The state store on PostgreSQL and MySQL (0007 PR2c-3b).

Runs only when DATABASE_URL names a PostgreSQL or MySQL server (the db-matrix leg of CI, or a local
run against a server of our own). Other runs skip these tests; SQLite tests cover the rest.
Each test starts from an empty schema: the tables are dropped, then created again by Store.
"""

import os
import time
from collections.abc import Iterator

import pytest
from sqlalchemy import insert
from sqlalchemy.schema import DropTable

from tgsolver.modules.storage.infrastructure.store import Store, messages, metadata

URL = os.environ.get("DATABASE_URL", "")
LIVE = URL.startswith(("postgresql", "mysql"))
CHAT = "chat-1"

pytestmark = pytest.mark.skipif(not LIVE, reason="DATABASE_URL is not a PostgreSQL or MySQL URL")


def _expect(actual: object, expected: object) -> None:
    if actual != expected:  # explicit raise, not assert: the S101 rule stays unexempted here
        raise AssertionError(f"{actual!r} != {expected!r}")


def _msg(msg_id: int, text: str = "salom") -> dict:
    return {
        "id": msg_id,
        "date": "2026-01-01T10:00:00+00:00",
        "sender": "Ali (@ali) [id=42]",
        "text": text,
    }


@pytest.fixture
def store() -> Iterator[Store]:
    s = Store(URL)
    with s.db.transaction() as tx:  # start from an empty schema
        for t in reversed(metadata.sorted_tables):
            tx.run(DropTable(t, if_exists=True))  # quotes reserved names such as usage
    s.close()
    s = Store(URL)  # creates the schema
    yield s
    s.close()


def test_add_is_idempotent_and_last_seen_reads_back(store: Store) -> None:
    _expect(store.add(CHAT, _msg(1), my_id=7), True)
    _expect(store.add(CHAT, _msg(1), my_id=7), False)
    _expect(store.add(CHAT, _msg(2, text="[empty]"), my_id=7), True)
    _expect(store.last_seen(CHAT), 2)


def test_record_sent_replaces_the_row_for_the_same_message(store: Store) -> None:
    store.record_sent(CHAT, [5, 6], "reply", "g", None, [1], "first")
    store.record_sent(CHAT, [5, 6], "reply", "g", None, [1], "second")
    _expect([r["msg_id"] for r in store.sent(CHAT, 5, "reply")], [5, 6])
    _expect([r["msg_id"] for r in store.sent(CHAT, 6, "reply")], [5, 6])
    _expect(store.sent(CHAT, 9, "reply"), [])


def test_finish_marks_messages_and_writes_a_job(store: Store) -> None:
    store.add(CHAT, _msg(1), my_id=7)
    store.finish(CHAT, 42, [1], "answered", detail="ok", answer="javob")
    _expect(len(store.jobs_since(0)), 1)
    _expect(store.last_job() is not None, True)
    _expect(store.pending_count(), 0)


def test_usage_cost_and_report_sum_exactly(store: Store) -> None:
    used = {"input": 10, "cache_create": 0, "cache_read": 5, "output": 3, "cost": 0.25}
    now = time.time()
    store.add_usage(CHAT, 1, "draft", "m1", used, now=now)
    store.add_usage(CHAT, 2, "draft", "m1", used, now=now)
    _expect(round(store.cost_between(0, now + 60), 6), 0.5)
    rows = store.usage_report(0)
    _expect(len(rows), 1)
    _expect(rows[0]["calls"], 2)


def test_alert_row_round_trips_through_replace(store: Store) -> None:
    store.alert_put("queue", (1.0, 2.0, "open"))
    store.alert_put("queue", (3.0, 4.0, "closed"))
    _expect(store.alert_row("queue"), (3.0, 4.0, "closed"))
    _expect(store.alert_state("queue"), "closed")


def _write_then_fail(store: Store) -> None:
    with store.db.transaction() as tx:
        tx.run(
            insert(messages).values(
                chat=CHAT,
                id=99,
                sender_id=1,
                sender="x",
                ts=1.0,
                text="t",
                media=None,
                reply_to=None,
                status="new",
            )
        )
        raise RuntimeError("boom")


def test_failed_transaction_rolls_back_every_write(store: Store) -> None:
    with pytest.raises(RuntimeError, match="boom"):
        _write_then_fail(store)
    _expect(store.last_seen(CHAT), None)


def test_reopen_keeps_rows_written_before(store: Store) -> None:
    store.add(CHAT, _msg(3), my_id=7)
    store.close()
    again = Store(URL)
    try:
        _expect(again.last_seen(CHAT), 3)
        _expect(again.add(CHAT, _msg(3), my_id=7), False)
    finally:
        again.close()
