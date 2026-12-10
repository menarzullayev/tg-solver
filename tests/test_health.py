"""Health alerts and the daily report (tgsolver/health.py). No Telegram, no network, injected clock."""

import collections
import datetime as dt
import json
import logging
import sqlite3
import time

import pytest
from rawsql import raw

from tgsolver.modules.runtime.domain import health_rules
from tgsolver.modules.runtime.domain.health_rules import TASHKENT, Thresholds
from tgsolver.modules.runtime.infrastructure import health
from tgsolver.modules.runtime.infrastructure.logging_setup import configure_logging
from tgsolver.modules.storage.infrastructure.store import Store

NOW = dt.datetime(2026, 11, 17, 12, 0, tzinfo=TASHKENT).timestamp()
TH = Thresholds(check_every_s=0)


def stamp(ts):
    return dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S,123")


def log_line(ts, msg, level="WARNING"):
    return f"{stamp(ts)} {level} {msg}"


@pytest.fixture
def env(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    db = data / "state.db"
    Store(db).close()
    return data, db


def write_log(data, lines):
    (data / "service.log").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_run(data, alive, pid=100):
    (data / "run.json").write_text(
        json.dumps({"pid": pid, "started": alive - 5000, "alive": alive}), encoding="utf-8"
    )


def sql(db, query, *args):
    c = sqlite3.connect(db)
    c.execute(query, args)
    c.commit()
    c.close()


def add_job(db, ts, outcome="replied", chat="g1"):
    sql(
        db,
        "INSERT INTO jobs (chat, sender_id, msg_ids, created, outcome, detail, answer) VALUES (?,?,?,?,?,?,?)",
        chat,
        1,
        "1",
        ts,
        outcome,
        "",
        "",
    )


def add_reply(db, ts, msg_id, chat="g1", kind="reply", deleted=0):
    sql(
        db,
        "INSERT INTO sent VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        chat,
        msg_id,
        msg_id,
        kind,
        chat,
        1,
        "1",
        "secret answer",
        None,
        ts,
        deleted,
    )


def add_cost(db, ts, cost, stage="solve", chat="g1"):
    sql(
        db,
        "INSERT INTO usage VALUES (?,?,?,?,?,?,?,?,?,?)",
        ts,
        chat,
        1,
        stage,
        "opus",
        1,
        0,
        0,
        1,
        cost,
    )


def sig_for(env, now=NOW, th=TH):
    data, db = env
    conn = Store(db)
    try:
        return health.collect(now, data, conn, th)
    finally:
        conn.close()


# ---------------------------------------------------------------- parsing


def test_parse_log_line_good_and_malformed():
    assert health_rules.parse_log_line(log_line(NOW, "hello"))[1:] == ("WARNING", "hello")
    for bad in [
        "",
        "Traceback (most recent call last):",
        "  File x line 3",
        "2026-13-45 99:99:99,1 INFO x",
        "\x00\x01",
    ]:
        assert health_rules.parse_log_line(bad) is None


def test_the_lines_the_service_writes_are_counted(env):
    # service.log is written by configure_logging (JSON lines); the burst alert reads it
    data, _ = env
    root = logging.getLogger()
    before = list(root.handlers), root.level
    handler = logging.FileHandler(data / "service.log", encoding="utf-8")
    try:
        configure_logging("INFO", handlers=[handler])
        for _ in range(3):
            logging.getLogger("tgsolver").warning("batch failed: server closed the connection")
        logging.getLogger("tgsolver").info("an info line may mention a rate limit")
    finally:
        handler.close()
        root.handlers[:], root.level = before
    sig = sig_for(env, now=time.time())
    assert sig.infra == {"connection_closed": 3}


def test_a_damaged_json_line_is_skipped():
    for bad in ["{", "{}", '{"timestamp": 5, "level": "info", "event": "x"}', "[1]"]:
        assert health_rules.parse_log_line(bad) is None


def test_infra_classes_and_levels():
    lines = [
        log_line(NOW - 10, "telegram connection: server closed the connection"),
        log_line(NOW - 20, "x: Telegram MCP tool timed out after 55s (code: GEN-TIMEOUT)"),
        log_line(NOW - 30, "list_messages: Rate limit exceeded (FloodGate): local pacing"),
        log_line(NOW - 40, "downloaded file is not readable by this service: a.jpg"),
        log_line(NOW - 50, "FloodWait of 30 seconds"),
        log_line(NOW - 60, "task not readable without them", level="INFO"),  # INFO never counts
        "garbage line without a timestamp: server closed the connection",
    ]
    got = health_rules.infra_errors(lines, NOW - 600)
    assert got == collections.Counter(
        connection_closed=1, timeout=1, rate_limit=1, not_readable=1, flood=1
    )


# ---------------------------------------------------------------- thresholds (boundaries)


def test_loop_silent_boundary(env):
    data, _ = env
    write_run(data, NOW - 600)  # exactly 10 min: not yet
    c = health_rules.conditions(sig_for(env), TH)
    assert c["loop_silent"][0] is False
    write_run(data, NOW - 601)
    assert health_rules.conditions(sig_for(env), TH)["loop_silent"][0] is True


def test_loop_silent_unknown_without_run_json_or_with_garbage(env):
    data, _ = env
    assert health_rules.conditions(sig_for(env), TH)["loop_silent"][0] is False  # missing
    for junk in ["", "not json", "[]", '{"pid": 1}', '{"alive": "soon"}']:
        (data / "run.json").write_text(junk)
        assert health_rules.conditions(sig_for(env), TH)["loop_silent"][0] is False


def test_loop_silent_planned_stop_is_not_an_alert(env):
    data, _ = env
    write_run(data, NOW - 3000, pid=77)
    (data / "stop.request").write_text(json.dumps({"pid": 77, "at": NOW - 2999, "by": "stop.ps1"}))
    assert health_rules.conditions(sig_for(env), TH)["loop_silent"][0] is False
    (data / "stop.request").write_text(json.dumps({"pid": 5}))  # someone else's stop
    assert health_rules.conditions(sig_for(env), TH)["loop_silent"][0] is True


def test_infra_burst_boundary(env):
    data, _ = env
    mk = lambda n, age=60: [
        log_line(NOW - age - i, "telegram connection: server closed the connection")
        for i in range(n)
    ]
    write_log(data, mk(2))
    assert health_rules.conditions(sig_for(env), TH)["infra_burst"][0] is False
    write_log(data, mk(3))
    assert health_rules.conditions(sig_for(env), TH)["infra_burst"][0] is True
    write_log(data, mk(3, age=601))  # older than 10 min
    assert health_rules.conditions(sig_for(env), TH)["infra_burst"][0] is False


def test_daily_cost_boundary_uses_tashkent_day(env):
    _, db = env
    add_cost(db, NOW - 3600, 20.0)
    assert health_rules.conditions(sig_for(env), TH)["daily_cost"][0] is False  # exactly $20
    add_cost(db, NOW - 1800, 0.01)
    assert health_rules.conditions(sig_for(env), TH)["daily_cost"][0] is True
    # yesterday (Tashkent) does not count: 23:30 on the 16th is before the day start
    start, _ = health_rules.day_bounds(dt.date(2026, 11, 17))
    sql(db, "DELETE FROM usage")
    add_cost(db, start - 1800, 50.0)
    assert health_rules.conditions(sig_for(env), TH)["daily_cost"][0] is False
    add_cost(db, start + 60, 25.0)
    assert health_rules.conditions(sig_for(env), TH)["daily_cost"][0] is True


def test_cost_threshold_configurable(env):
    _, db = env
    add_cost(db, NOW - 60, 6.0)
    th = Thresholds(daily_cost_usd=5.0, check_every_s=0)
    assert health_rules.conditions(sig_for(env, th=th), th)["daily_cost"][0] is True


def test_no_replies_needs_history_and_ignores_drafts_chat(env):
    _, db = env
    assert sig_for(env).replies_24h is None  # empty db: unknown, no alert
    assert health_rules.conditions(sig_for(env), TH)["no_replies_24h"][0] is False
    add_job(db, NOW - 3 * 3600)  # only 3 h of history
    assert health_rules.conditions(sig_for(env), TH)["no_replies_24h"][0] is False
    sql(db, "DELETE FROM jobs")
    add_job(db, NOW - 30 * 3600)
    assert (
        health_rules.conditions(sig_for(env), TH)["no_replies_24h"][0] is True
    )  # 30 h of history, no replies
    add_reply(db, NOW - 25 * 3600, 1)  # older than 24 h
    assert health_rules.conditions(sig_for(env), TH)["no_replies_24h"][0] is True
    add_reply(db, NOW - 3600, 2, chat="me")  # a draft chat reply is not a group reply
    assert health_rules.conditions(sig_for(env), TH)["no_replies_24h"][0] is True
    add_reply(db, NOW - 3600, 3)
    assert health_rules.conditions(sig_for(env), TH)["no_replies_24h"][0] is False


# ---------------------------------------------------------------- restart detection


def crash_text(*runs):
    return "".join(f"--- run pid={pid} started {stamp(ts)[:19]}\n" for pid, ts in runs)


def test_find_restarts_planned_vs_not():
    lines = (
        crash_text((1, NOW - 9000), (2, NOW - 5000), (3, NOW - 100)) + "Fatal Python error: x\n"
    ).splitlines()
    r = health_rules.find_restarts(lines, planned={1})
    assert [(x.pid, x.prev_pid, x.planned) for x in r] == [(2, 1, True), (3, 2, False)]
    assert health_rules.find_restarts([], set()) == []
    assert (
        health_rules.find_restarts(crash_text((1, NOW)).splitlines(), set()) == []
    )  # the first run is no restart


def test_unplanned_restart_signal_and_window(env):
    data, _ = env
    (data / "crash.log").write_text(crash_text((1, NOW - 9000), (2, NOW - 600)))
    sig = sig_for(env)
    assert [r.pid for r in sig.unplanned] == [2]
    assert health_rules.conditions(sig, TH)["unplanned_restart"][0] is True
    # the next start logged "previous run pid=1 was stopped by stop.ps1": planned
    write_log(
        data,
        [
            log_line(
                NOW - 590,
                "previous run pid=1 was stopped by stop.ps1 at 2026-11-17 11:50:00",
                level="INFO",
            )
        ],
    )
    assert health_rules.conditions(sig_for(env), TH)["unplanned_restart"][0] is False
    # planned via the durable jsonl written by stop.ps1
    (data / "service.log").unlink()
    (data / health_rules.PLANNED_FILE).write_text(
        json.dumps({"pid": 1, "at": NOW - 601, "by": "stop.ps1"}) + "\n"
    )
    assert health_rules.conditions(sig_for(env), TH)["unplanned_restart"][0] is False


def test_old_unplanned_restart_is_outside_window(env):
    data, _ = env
    (data / "crash.log").write_text(crash_text((1, NOW - 9000), (2, NOW - 1801)))
    assert health_rules.conditions(sig_for(env), TH)["unplanned_restart"][0] is False


def test_missing_and_malformed_crash_log(env):
    data, _ = env
    assert sig_for(env).unplanned == []
    (data / "crash.log").write_bytes(
        b"\xff\xfe--- run pid=abc started never\n--- run pid=9 started 2026-99-99 99:99:99\n"
    )
    assert sig_for(env).unplanned == []


# ---------------------------------------------------------------- engine: dedupe and recovery


def active_sig(**kw):
    s = health_rules.Signals(now=NOW)
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def run_engine(db, sig, now):
    conn = Store(db)
    eng = health_rules.AlertEngine(conn, TH)
    sent = eng.step(sig, now)
    for p in sent:
        eng.commit(p)
    conn.close()
    return [p.text for p in sent]


def test_dedupe_once_per_hour_then_reminder(env):
    _, db = env
    sig = active_sig(cost_today=25.0)
    first = run_engine(db, sig, NOW)
    assert len(first) == 1 and "daily_cost" in first[0] and "$25.00" in first[0]
    assert run_engine(db, sig, NOW + 60) == []
    assert run_engine(db, sig, NOW + 3599) == []
    again = run_engine(db, sig, NOW + 3600)
    assert len(again) == 1 and "davom" in again[0]


def test_recovered_message_once(env):
    _, db = env
    run_engine(db, active_sig(cost_today=25.0), NOW)
    rec = run_engine(db, active_sig(cost_today=1.0), NOW + 1200)
    assert len(rec) == 1 and rec[0].startswith("TIKLANDI") and "20 daq" in rec[0]
    assert run_engine(db, active_sig(cost_today=1.0), NOW + 1300) == []


def test_flapping_inside_the_hour_stays_silent_without_orphan_recovery(env):
    _, db = env
    run_engine(db, active_sig(cost_today=25.0), NOW)
    run_engine(db, active_sig(cost_today=1.0), NOW + 600)  # recovered (sent)
    assert (
        run_engine(db, active_sig(cost_today=25.0), NOW + 900) == []
    )  # again active inside the hour: suppressed
    assert (
        run_engine(db, active_sig(cost_today=1.0), NOW + 1000) == []
    )  # clears: no "recovered" for an unsent alert
    assert run_engine(
        db, active_sig(cost_today=25.0), NOW + 3700
    )  # a new episode after the hour is announced


def test_types_are_independent(env):
    _, db = env
    msgs = run_engine(db, active_sig(cost_today=25.0, infra=collections.Counter(timeout=3)), NOW)
    assert {m.split("[")[1].split("]")[0] for m in msgs} == {"daily_cost", "infra_burst"}


def test_state_persists_across_engine_instances_and_table_created(env):
    _, db = env
    run_engine(db, active_sig(cost_today=25.0), NOW)
    c = Store(db)
    assert raw(c, "SELECT type, state FROM health_alerts").fetchall() == [
        ("daily_cost", "alerting")
    ]
    c.close()
    assert run_engine(db, active_sig(cost_today=25.0), NOW + 10) == []  # a new engine remembers


def test_store_open_is_idempotent_and_creates_alert_table(env):
    _, db = env
    for _ in range(2):
        c = Store(db)
        assert raw(c, "SELECT count(*) FROM health_alerts").fetchone()[0] == 0
        c.close()


# ---------------------------------------------------------------- tick


def test_tick_quiet_system_sends_nothing_before_report_hour(env):
    data, db = env
    early = dt.datetime(2026, 11, 17, 8, 0, tzinfo=TASHKENT).timestamp()
    write_run(data, early - 5)
    assert health.tick(early, data_dir=data, db_path=db, th=TH) == []


def test_tick_sends_and_retries_when_send_fails(env):
    data, db = env
    early = dt.datetime(2026, 11, 17, 8, 0, tzinfo=TASHKENT).timestamp()
    add_cost(db, early - 60, 30.0)
    mon = health.Monitor(data, db, TH)
    boxes = []

    def broken(text):
        raise RuntimeError("telegram down")

    assert mon.tick(early, broken) == []
    assert mon.tick(early + 1, boxes.append) and "daily_cost" in boxes[0]  # not lost
    assert mon.tick(early + 2, boxes.append) == [] and len(boxes) == 1


def test_tick_is_throttled(env):
    data, db = env
    add_cost(db, NOW - 60, 30.0)
    mon = health.Monitor(data, db, Thresholds(check_every_s=60))
    assert mon.tick(NOW)
    assert mon.tick(NOW + 5) == []


def test_tick_never_raises_on_empty_dir_and_db(tmp_path):
    data = tmp_path / "empty"
    data.mkdir()
    db = tmp_path / "none.db"  # a db file that does not exist yet and has no tables
    out = health.tick(NOW, data_dir=data, db_path=db, th=TH)  # no run.json, no logs, no tables
    assert not [m for m in out if m.startswith("ALERT")]


def test_daily_report_once_per_day_at_nine(env):
    data, db = env
    day = dt.date(2026, 11, 16)
    s, _ = health_rules.day_bounds(day)
    add_job(db, s + 100)
    nine = dt.datetime(2026, 11, 17, 9, 0, tzinfo=TASHKENT).timestamp()
    mon = health.Monitor(data, db, TH)
    reports = lambda msgs: [m for m in msgs if m.startswith("## ")]
    out = reports(mon.tick(nine))
    assert len(out) == 1 and out[0].startswith("## tg-solver kunlik hisobot: 2026-11-16")
    assert reports(mon.tick(nine + 600)) == []
    assert reports(mon.tick(nine + 86400))[0].startswith("## tg-solver kunlik hisobot: 2026-11-17")


# ---------------------------------------------------------------- daily report numbers


def report_db(db):
    day = dt.date(2026, 11, 16)
    s, e = health_rules.day_bounds(day)
    for i, o in enumerate(
        ["ignored"] * 5 + ["replied"] * 3 + ["draft", "draft_cannot_solve", "failed"]
    ):
        add_job(db, s + 100 + i, o, chat="alpha" if i % 2 else "beta")
    add_job(db, s - 10, "replied")  # yesterday's: outside
    add_job(db, e + 10, "replied")  # tomorrow's: outside
    add_reply(db, s + 200, 10, chat="alpha")
    add_reply(db, s + 300, 11, chat="alpha", deleted=1)
    add_reply(db, s + 400, 12, chat="8860264905")
    add_reply(db, s + 500, 13, chat="me")  # drafts chat: not an answer
    add_reply(db, s + 600, 14, chat="alpha", kind="question")
    add_reply(db, s - 50, 15, chat="alpha")  # outside
    add_cost(db, s + 10, 1.5, "solve", "alpha")
    add_cost(db, s + 20, 0.5, "solve", "beta")
    add_cost(db, s + 30, 0.25, "triage", "beta")
    add_cost(db, e + 5, 9.0, "solve", "beta")  # outside
    return day


def test_report_numbers(env):
    _, db = env
    day = report_db(db)
    text = health.build_daily_report(
        db,
        day,
        infra=collections.Counter(timeout=4, flood=1),
        restarts=[health_rules.Restart(2, 1, NOW, True), health_rules.Restart(3, 2, NOW, False)],
    )
    lines = text.splitlines()
    assert lines[0] == "## tg-solver kunlik hisobot: 2026-11-16 (Toshkent)"
    assert "- Ishlar: 11: ignored 5, replied 3, draft 1, draft_cannot_solve 1, failed 1" in text
    assert "- Javoblar (guruhga): 3 (o'chirilgan 1)" in text
    assert "- Qoralamalar: 2" in text
    assert "- Savollar: 1" in text
    assert "- Xarajat: $2.25: solve $2.00, triage $0.25" in text
    assert "- Infratuzilma xatolari: timeout 4, flood 1" in text
    assert "- Qayta ishga tushishlar: 2 (rejasiz 1)" in text
    assert "- alpha: javob 2" in text
    assert "- shaxsiy chat: javob 1" in text  # numeric chat id is masked
    assert "8860264905" not in text


def test_report_has_no_message_text_or_names(env):
    _, db = env
    day = report_db(db)
    sql(
        db,
        "INSERT INTO messages VALUES ('alpha', 1, 5, 'Secret Person', ?, 'private words', NULL, NULL, 'done')",
        health_rules.day_bounds(day)[0] + 5,
    )
    text = health.build_daily_report(db, day)
    assert (
        "secret answer" not in text and "Secret Person" not in text and "private words" not in text
    )


def test_report_empty_db_and_optional_lines(env):
    _, db = env
    text = health.build_daily_report(db, dt.date(2026, 11, 16))
    assert (
        "- Ishlar: 0" in text
        and "- Javoblar (guruhga): 0 (o'chirilgan 0)" in text
        and "- Xarajat: $0.00" in text
    )
    assert "Infratuzilma" not in text and "Qayta ishga" not in text and "Faol guruhlar" not in text
    assert "yo'q" in health.build_daily_report(
        db, dt.date(2026, 11, 16), infra=collections.Counter()
    )


def test_report_accepts_open_connection(env):
    _, db = env
    day = report_db(db)
    c = Store(db)
    assert health.build_daily_report(c, day) == health.build_daily_report(db, day)
    raw(c, "SELECT 1")  # still open: the report did not close it
    c.close()
