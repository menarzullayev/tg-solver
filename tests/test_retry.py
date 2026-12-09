import threading

import pytest

from tgsolver.modules.storage.infrastructure import retry
from tgsolver.modules.storage.domain import retry_policy
from tgsolver.modules.storage.domain.retry_policy import classify_error
from tgsolver.modules.storage.infrastructure.retry import (
    record_failure,
    due,
    mark_done,
    summary_for_stale,
    open_db,
)

INFRA_MSGS = [
    "downloaded file is not readable by this service: x.jpg; the shared Telegram server runs elevated, restart it",
    "telegram connection: server closed the connection",
    "send_file: Telegram MCP tool timed out after 55s (code: GEN-TIMEOUT)",
    "mcp-share: the shared server restarted; retry the call",
    "Rate limit reached",
    "FloodWait of 276 seconds",
    "FLOOD_WAIT_427",
    "[WinError 10054] connection reset by peer",
    "Connection refused",
]


@pytest.mark.parametrize("text", INFRA_MSGS)
def test_infra_messages(text):
    assert classify_error(text) == "infra"
    assert classify_error(RuntimeError(text)) == "infra"


@pytest.mark.parametrize(
    "text",
    [
        "model returned no solution",
        "schema validation failed: final_answer missing",
        "draft_cannot_solve",
    ],
)
def test_content_messages(text):
    assert classify_error(text) == "content"


@pytest.mark.parametrize(
    "text",
    [
        "Bad Request: chat not found",
        "message to reply not found",
        "the message was deleted",
        "bot was kicked from the group chat",
    ],
)
def test_permanent_messages(text):
    assert classify_error(text) == "permanent"


def test_negative_unknown_and_empty_are_content():
    assert classify_error("something strange happened") == "content"
    assert classify_error("") == "content"
    assert classify_error(None) == "content"
    assert classify_error(ValueError("bad value")) == "content"


def test_builtin_transport_exceptions_are_infra():
    assert classify_error(TimeoutError()) == "infra"
    assert classify_error(ConnectionResetError()) == "infra"


@pytest.fixture
def db(tmp_path):
    d = open_db(tmp_path / "state.db")
    yield d
    d.close()


K = ("chat1", 100)
T0 = 1_000_000.0


def test_infra_schedule(db):
    t, waits = T0, []
    for _ in range(7):
        d = record_failure(db, K, "server closed the connection", t)
        assert d.action == "retry_at" and d.error_class == "infra"
        waits.append(d.when - t)
        t = d.when
    assert waits[:5] == [60, 180, 600, 1800, 1800]
    # the 2 h window is closed by a retry exactly at first_failed + 2 h
    assert t - T0 <= retry_policy.STALE_AFTER


def test_stale_after_two_hours(db):
    t = T0
    while True:
        d = record_failure(db, K, "timed out", t)
        if d.action == "stale":
            break
        assert d.action == "retry_at"
        t = d.when
    assert t - T0 == retry_policy.STALE_AFTER
    assert retry.status_of(db, K) == "stale"
    assert due(db, t + 10**6) == []


def test_boundary_just_before_two_hours(db):
    record_failure(db, K, "timed out", T0)
    d = record_failure(db, K, "timed out", T0 + retry_policy.STALE_AFTER - 1)
    assert d.action == "retry_at" and d.when == T0 + retry_policy.STALE_AFTER
    assert record_failure(db, K, "timed out", T0 + retry_policy.STALE_AFTER).action == "stale"


def test_due_sweeps_to_stale_when_service_was_down(db):
    record_failure(db, K, "timed out", T0)
    assert due(db, T0 + 59) == []
    assert due(db, T0 + 60) == [K]
    assert (
        due(db, T0 + retry_policy.STALE_AFTER + 1) == []
    )  # nobody retried in time -> stale, not due
    assert retry.status_of(db, K) == "stale"


def test_content_three_attempts_then_drop(db):
    d1 = record_failure(db, K, "model returned no solution", T0)
    assert (d1.action, d1.when) == ("retry_at", T0)
    assert record_failure(db, K, "model returned no solution", T0 + 15).action == "retry_at"
    d3 = record_failure(db, K, "model returned no solution", T0 + 30)
    assert d3.action == "drop" and d3.error_class == "content"
    assert due(db, T0 + 10**6) == []


def test_unknown_error_follows_content_rules(db):
    for i in range(2):
        assert record_failure(db, K, "weird", T0 + i).action == "retry_at"
    assert record_failure(db, K, "weird", T0 + 2).action == "drop"


def test_permanent_never_retried(db):
    d = record_failure(db, K, "chat not found", T0)
    assert d.action == "drop" and d.error_class == "permanent"
    assert due(db, T0 + 10**6) == []


def test_due_and_mark_done(db):
    record_failure(db, K, "timed out", T0)
    record_failure(db, ("c2", 5), "timed out", T0)
    assert sorted(due(db, T0 + 60), key=str) == sorted([K, ("c2", 5)], key=str)
    mark_done(db, K)
    mark_done(db, K)  # idempotent
    assert due(db, T0 + 60) == [("c2", 5)]
    assert retry.status_of(db, K) == "done"


def test_kind_is_part_of_key(db):
    record_failure(db, ("c", 1, "dm"), "timed out", T0)
    assert due(db, T0 + 60) == [("c", 1, "dm")]
    assert retry.status_of(db, ("c", 1)) is None


def test_persistence_across_reopen(tmp_path):
    p = tmp_path / "state.db"
    d = open_db(p)
    record_failure(d, K, "timed out", T0)
    record_failure(d, K, "timed out", T0 + 60)  # attempts = 2, next at +180
    d.close()
    d = open_db(p)  # "restart"
    assert due(d, T0 + 60 + 179) == []
    assert due(d, T0 + 60 + 180) == [K]
    nxt = record_failure(d, K, "timed out", T0 + 240)
    assert nxt.when - (T0 + 240) == 600  # third failure: the 10 min step, not a reset
    d.close()


def test_class_change_restarts_schedule_but_keeps_first_failed(db):
    record_failure(db, K, "timed out", T0)
    d = record_failure(db, K, "model returned no solution", T0 + 60)
    assert d.action == "retry_at" and d.when == T0 + 60
    d = record_failure(db, K, "timed out", T0 + 61)
    assert d.when == T0 + 61 + 60


def test_refailure_after_done_starts_fresh(db):
    record_failure(db, K, "timed out", T0)
    mark_done(db, K)
    d = record_failure(db, K, "timed out", T0 + 5000)
    assert d.when == T0 + 5000 + 60


def test_summary_only_once_and_counts_only(db):
    for i in range(3):
        record_failure(db, ("g1", i), "timed out", T0)
    record_failure(db, ("g2", 9), "timed out", T0)
    assert summary_for_stale(db, T0 + 100) is None  # nothing stale yet
    late = T0 + retry_policy.STALE_AFTER + 1
    for i in range(3):
        due(db, late)
    text = summary_for_stale(db, late)
    assert text and "4" in text and "2 ta chat" in text
    assert "g1" not in text and "timed out" not in text
    assert summary_for_stale(db, late + 1) is None  # only once


def test_summary_rate_limited_per_hour_and_batches_next_hour(db):
    late = T0 + retry_policy.STALE_AFTER + 1
    record_failure(db, ("a", 1), "timed out", T0)
    assert summary_for_stale(db, late) is not None
    record_failure(db, ("b", 1), "timed out", late)
    record_failure(db, ("b", 1), "timed out", late + retry_policy.STALE_AFTER)  # becomes stale
    assert (
        summary_for_stale(db, late + retry_policy.STALE_AFTER) is not None
    )  # an hour later: allowed


def test_summary_ignores_content_drops(db):
    for i in range(3):
        record_failure(db, K, "no solution", T0 + i)
    assert summary_for_stale(db, T0 + 10**5) is None


def test_thread_safety(tmp_path):
    d = open_db(tmp_path / "state.db")
    errors = []

    def work(n):
        try:
            for i in range(30):
                record_failure(d, (f"c{n}", i), "timed out", T0)
                due(d, T0 + 100)
        except Exception as e:  # pragma: no cover
            errors.append(e)

    ts = [threading.Thread(target=work, args=(n,)) for n in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors
    assert len(due(d, T0 + 100)) == 180
    d.close()


def test_second_connection_sees_wal_data(tmp_path):
    p = tmp_path / "state.db"
    a, b = open_db(p), open_db(p)
    record_failure(a, K, "timed out", T0)
    assert due(b, T0 + 60) == [K]
    a.close()
    b.close()


@pytest.mark.parametrize(
    "text",
    [
        "claude: budget exceeded",
        "opus: budget exceeded (error_max_budget_usd): Reached maximum budget ($1)",
        "error_max_budget_usd",
        "terminal_reason budget_exhausted",
    ],
)
def test_budget_messages_are_their_own_class_never_infra(text):
    assert classify_error(text) == "budget"
    assert classify_error(RuntimeError(text)) == "budget"


def test_a_budget_failure_is_dropped_at_once_and_never_retried(tmp_path):
    from tgsolver.modules.storage.infrastructure import retry

    db = retry.open_db(tmp_path / "r.db")
    key = ("grp", 7)
    dec = retry.record_failure(
        db, key, RuntimeError("opus: budget exceeded (error_max_budget_usd)"), 1000.0
    )
    assert (dec.action, dec.error_class) == ("drop", "budget")
    assert retry.due(db, 10_000.0) == []
    assert retry.status_of(db, key) == retry_policy.DROPPED
    # the same message after an earlier infra failure of the same key starts the budget story over and still drops
    dec2 = retry.record_failure(db, ("grp", 8), RuntimeError("timeout after 300s"), 2000.0)
    assert dec2.action == "retry_at"
    dec3 = retry.record_failure(db, ("grp", 8), RuntimeError("budget exceeded"), 2100.0)
    assert (dec3.action, dec3.error_class) == ("drop", "budget")
    assert retry.due(db, 99_999.0) == []


@pytest.mark.parametrize(
    "text", ["opus: timeout after 300s", "claude: timeout after 180s", "sonnet: timeout after 300s"]
)
def test_llm_timeouts_are_their_own_class(text):
    assert classify_error(text) == "timeout"
    assert classify_error(RuntimeError(text)) == "timeout"


@pytest.mark.parametrize(
    "text",
    [
        "send_file: Telegram MCP tool timed out after 55s (code: GEN-TIMEOUT)",
        "Connection timed out",
        "read timed out",
    ],
)
def test_transport_timeouts_stay_infra(text):
    assert classify_error(text) == "infra"


def test_an_llm_timeout_gets_one_retry_after_three_minutes_then_is_dropped(tmp_path):
    from tgsolver.modules.storage.infrastructure import retry

    db = retry.open_db(tmp_path / "t.db")
    key = ("grp", 7)
    d1 = retry.record_failure(db, key, RuntimeError("opus: timeout after 300s"), 1000.0)
    assert (d1.action, d1.error_class, d1.when) == (
        "retry_at",
        "timeout",
        1000.0 + retry_policy.LLM_TIMEOUT_DELAY,
    )
    assert retry.due(db, 1000.0 + retry_policy.LLM_TIMEOUT_DELAY - 1) == []
    assert retry.due(db, 1000.0 + retry_policy.LLM_TIMEOUT_DELAY) == [key]
    d2 = retry.record_failure(db, key, RuntimeError("opus: timeout after 300s"), 1200.0)
    assert (d2.action, d2.error_class) == ("drop", "timeout")
    assert retry.status_of(db, key) == retry_policy.DROPPED
    assert retry.due(db, 99_999.0) == []


def test_a_timeout_after_an_infra_failure_starts_its_own_count(tmp_path):
    from tgsolver.modules.storage.infrastructure import retry

    db = retry.open_db(tmp_path / "t.db")
    key = ("grp", 9)
    assert (
        retry.record_failure(db, key, RuntimeError("server closed the connection"), 1000.0).action
        == "retry_at"
    )
    d = retry.record_failure(db, key, RuntimeError("opus: timeout after 300s"), 1100.0)
    assert (d.action, d.error_class) == ("retry_at", "timeout")  # the timeout schedule starts over
    assert (
        retry.record_failure(db, key, RuntimeError("opus: timeout after 300s"), 1300.0).action
        == "drop"
    )
