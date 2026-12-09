"""Owner decision of 2026-11-10: how the last run ended is written down (tgsolver/lifecycle.py)."""

import json
import logging
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from tgsolver.modules.runtime.infrastructure.lifecycle import Lifecycle

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def records(caplog):
    caplog.set_level(logging.INFO, logger="tgsolver")
    return lambda: [r.getMessage() for r in caplog.records]


def run(tmp_path, pid, t=1000.0, booted=0.0):
    return Lifecycle(tmp_path, clock=lambda: t, pid=pid, booted=lambda: booted)


def test_a_killed_run_is_reported_at_the_next_start(tmp_path, records):
    first = run(tmp_path, pid=11)
    first.begin()
    first.heartbeat()  # then killed: no end()
    second = run(tmp_path, pid=22, t=2000.0)
    second.begin()
    msgs = records()
    assert any("previous run pid=11" in m and "ended without stopping" in m for m in msgs), msgs
    assert json.loads((tmp_path / "run.json").read_text())["pid"] == 22


def test_a_clean_stop_is_not_reported(tmp_path, records):
    first = run(tmp_path, pid=11)
    first.begin()
    first.end("exit")
    assert not (tmp_path / "run.json").exists()
    run(tmp_path, pid=22).begin()
    assert not any("previous run" in m for m in records())  # NEGATIVE: no false alarm
    assert "stopping: exit" in records()


def test_a_stop_ps1_kill_is_told_apart_from_a_crash(tmp_path, records):
    run(tmp_path, pid=11).begin()
    (tmp_path / "stop.request").write_text(
        '﻿{"pid": 11, "at": 1500, "by": "stop.ps1"}', encoding="utf-8"
    )
    run(tmp_path, pid=22).begin()
    msgs = records()
    assert any("pid=11 was stopped by stop.ps1" in m for m in msgs), msgs
    assert not any("ended without stopping" in m for m in msgs)
    assert not (tmp_path / "stop.request").exists()


def test_a_stop_request_for_another_pid_does_not_excuse_a_kill(tmp_path, records):
    run(tmp_path, pid=11).begin()
    (tmp_path / "stop.request").write_text('{"pid": 99, "at": 1500}', encoding="utf-8")
    run(tmp_path, pid=22).begin()
    assert any("pid=11" in m and "ended without stopping" in m for m in records())  # NEGATIVE


def test_a_crash_line_of_that_run_is_quoted(tmp_path, records):
    run(tmp_path, pid=11, t=0.0).begin()
    (tmp_path / "crash.log").write_text(
        "Fatal Python error: Segmentation fault\n", encoding="utf-8"
    )
    run(tmp_path, pid=22).begin()
    assert any("crash.log: Fatal Python error: Segmentation fault" in m for m in records())


def test_heartbeat_is_written_at_most_once_a_minute(tmp_path):
    t = [1000.0]
    life = Lifecycle(tmp_path, clock=lambda: t[0], pid=5)
    life.begin()
    life.heartbeat()
    t[0] = 1030.0
    life.heartbeat()
    assert json.loads((tmp_path / "run.json").read_text())["alive"] == 1000.0
    t[0] = 1061.0
    life.heartbeat()
    assert json.loads((tmp_path / "run.json").read_text())["alive"] == 1061.0


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="Windows process semantics: the hard-killed process must leave run.json; not reproduced on Linux CI",
)
def test_a_real_process_killed_hard_is_reported(tmp_path):
    """End to end: a child process that is terminated (as Stop-Process and a closing job do) leaves run.json."""
    code = (
        "import sys, time; sys.path.insert(0, {root!r}); from pathlib import Path; "
        "from tgsolver.modules.runtime.infrastructure.lifecycle import Lifecycle; l = Lifecycle(Path({d!r})); l.begin(); l.install(); "
        "import os; print('up', os.getpid(), flush=True); time.sleep(60)"
    ).format(root=str(ROOT), d=str(tmp_path))
    p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    up, pid = (
        p.stdout.readline().split()
    )  # in a Windows venv python.exe is a launcher: p.pid is not the child
    assert up == "up"
    os.kill(int(pid), signal.SIGTERM)  # TerminateProcess on Windows
    p.wait(10)
    assert json.loads((tmp_path / "run.json").read_text())["pid"] == int(pid)
    life = Lifecycle(tmp_path, pid=os.getpid())
    line = life.report_previous() or ""
    assert "ended without stopping" in line
    assert "crash.log:" not in line  # NEGATIVE: the run's own header line in crash.log is no crash


def test_a_real_process_that_exits_normally_cleans_up(tmp_path):
    code = (
        "import sys; sys.path.insert(0, {root!r}); from pathlib import Path; "
        "from tgsolver.modules.runtime.infrastructure.lifecycle import Lifecycle; l = Lifecycle(Path({d!r})); l.begin(); l.install()"
    ).format(root=str(ROOT), d=str(tmp_path))
    subprocess.run([sys.executable, "-c", code], check=True, timeout=30)
    assert not (tmp_path / "run.json").exists()  # NEGATIVE: atexit removed it


def test_a_computer_restart_is_named_as_such(tmp_path, records):
    run(tmp_path, pid=11, t=1000.0).begin()
    run(
        tmp_path, pid=22, t=5000.0, booted=4000.0
    ).begin()  # the computer started after run 11 began
    msgs = records()
    assert any("pid=11" in m and "ended with the computer" in m for m in msgs), msgs
    assert not any("killed from outside" in m for m in msgs)


def test_a_kill_after_the_boot_is_not_blamed_on_a_restart(tmp_path, records):
    run(tmp_path, pid=11, t=5000.0).begin()
    run(tmp_path, pid=22, t=6000.0, booted=4000.0).begin()  # NEGATIVE: booted before run 11 began
    assert any("pid=11" in m and "killed from outside" in m for m in records())


def test_boot_time_is_in_the_past():
    import time
    from tgsolver.modules.runtime.infrastructure.lifecycle import boot_time

    b = boot_time()
    assert b is not None and 0 < time.time() - b < 400 * 86400


def test_a_run_that_finds_its_own_pid_in_run_json_reports_nothing(tmp_path, records):
    run(tmp_path, pid=11, t=1000.0).begin()
    run(tmp_path, pid=11, t=1100.0).begin()  # NEGATIVE: same pid, nothing to report
    assert not any("ended" in m or "stopped by" in m for m in records())


def test_an_old_crash_log_is_not_quoted_for_a_later_kill(tmp_path, records):
    crash = tmp_path / "crash.log"
    crash.write_text("Fatal Python error: old\n", encoding="utf-8")
    os.utime(crash, (500.0, 500.0))  # written before the previous run started
    run(tmp_path, pid=11, t=1000.0).begin()
    run(tmp_path, pid=22, t=2000.0).begin()
    msgs = records()
    assert any("pid=11" in m and "killed from outside or crashed" in m for m in msgs), msgs
    assert not any("crash.log:" in m for m in msgs)


def test_run_json_that_cannot_be_written_is_only_a_warning(tmp_path, records):
    lc = run(tmp_path, pid=11, t=1000.0)
    lc.run_file.mkdir()  # os.replace onto a directory fails: OSError
    lc.begin()  # must not raise
    assert any("run.json not written" in m for m in records())


def test_end_runs_once_and_tolerates_a_missing_run_json(tmp_path, records):
    lc = run(tmp_path, pid=11, t=1000.0)
    lc.begin()
    lc.end("first")
    lc.end("second")  # NEGATIVE: second call does nothing
    msgs = records()
    assert msgs.count("stopping: first") == 1 and not any("second" in m for m in msgs)
    assert not (tmp_path / "run.json").exists()


def test_end_survives_a_run_json_it_cannot_remove(tmp_path):
    lc = run(tmp_path, pid=11, t=1000.0)
    lc.run_file.mkdir()  # unlink fails on a directory: OSError is swallowed
    lc.end("exit")
    assert lc.ended


def test_sigterm_handler_ends_the_run_and_exits_clean(tmp_path, records):
    lc = run(tmp_path, pid=11, t=1000.0)
    lc.begin()
    with pytest.raises(SystemExit) as exc:
        lc._on_signal(signal.SIGTERM, None)
    assert exc.value.code == 0
    assert not (tmp_path / "run.json").exists()
    assert any("signal SIGTERM" in m for m in records())


def test_install_in_a_child_records_an_uncaught_error_and_a_signal(tmp_path):
    code = (
        "import logging, signal, sys\n"
        "from pathlib import Path\n"
        "from tgsolver.modules.runtime.infrastructure.lifecycle import Lifecycle\n"
        "logging.basicConfig(level=logging.INFO)\n"
        f"lc = Lifecycle(Path({str(tmp_path)!r}), pid=None)\n"
        "lc.begin()\n"
        "lc.install()\n"
        "if sys.argv[1] == 'raise':\n"
        "    raise RuntimeError('boom')\n"
        "signal.raise_signal(signal.SIGINT)\n"
    )
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    raised = subprocess.run(
        [sys.executable, "-c", code, "raise"], capture_output=True, text=True, timeout=60, env=env
    )
    assert raised.returncode != 0
    assert "uncaught RuntimeError: boom" in raised.stderr
    assert not (tmp_path / "run.json").exists()
    assert "--- run pid=" in (tmp_path / "crash.log").read_text(encoding="utf-8")

    sig = subprocess.run(
        [sys.executable, "-c", code, "signal"], capture_output=True, text=True, timeout=60, env=env
    )
    assert sig.returncode == 0
    assert "signal SIGINT" in sig.stderr
    assert not (tmp_path / "run.json").exists()
