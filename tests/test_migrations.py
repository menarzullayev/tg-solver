"""Alembic 0001 on a state.db written by the pre-SQLAlchemy build (0007 PR2c-3c).

The migration creates only the missing tables and never drops one: the rows of the old file stay,
and so do they after a downgrade (a no-op by design).
"""

import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from test_store_old_schema import _old_db

ROOT = Path(__file__).resolve().parent.parent


def _expect(actual: object, expected: object) -> None:
    if actual != expected:  # explicit raise, not assert: the S101 rule stays unexempted here
        raise AssertionError(f"{actual!r} != {expected!r}")


def _state(path: Path) -> tuple[list[str], int]:
    con = sqlite3.connect(path)
    try:
        tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        return sorted(tables), con.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
    finally:
        con.close()


@pytest.fixture
def old_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "state.db"
    _old_db(path)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{path.as_posix()}")
    return path


def _cfg() -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    return cfg


def test_upgrade_adds_missing_tables_and_keeps_rows(old_file: Path) -> None:
    before_tables, before_rows = _state(old_file)
    command.upgrade(_cfg(), "head")
    after_tables, after_rows = _state(old_file)
    _expect(after_rows, before_rows)
    _expect(set(before_tables) <= set(after_tables), True)
    _expect({"mirror", "retry_queue", "retry_meta"} <= set(after_tables), True)


def test_aiosqlite_url_runs_the_same_migration(
    old_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # CI's sqlite leg sets the +aiosqlite form; it must migrate the same file the pysqlite way
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{old_file.as_posix()}")
    before_tables, before_rows = _state(old_file)
    command.upgrade(_cfg(), "head")
    after_tables, after_rows = _state(old_file)
    _expect(after_rows, before_rows)
    _expect(set(before_tables) <= set(after_tables), True)


def test_downgrade_drops_nothing(old_file: Path) -> None:
    command.upgrade(_cfg(), "head")
    tables, rows = _state(old_file)
    command.downgrade(_cfg(), "base")
    _expect(_state(old_file), (tables, rows))
