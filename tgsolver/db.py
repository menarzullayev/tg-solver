"""The state database: a SQLAlchemy 2 async engine behind a sync facade (python-dependencies.md).

The workers are threads, so each call blocks on one private event loop. One lock keeps one
transaction at a time, as the former single sqlite connection did (DECISION-006 T6).
"""

import asyncio
import threading
from collections.abc import Coroutine, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, TypeVar

from sqlalchemy import MetaData
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

T = TypeVar("T")


def database_url(target: Any, read_only: bool = False) -> str:
    """A DATABASE_URL of any dialect, or a plain path, which means the SQLite file at that path.
    `read_only` opens an existing SQLite file without write access (reports and measurements)."""
    s = str(target)
    if read_only and "://" not in s:
        return f"sqlite+aiosqlite:///file:{Path(s).as_posix()}?mode=ro&uri=true"
    if "://" not in s:
        return f"sqlite+aiosqlite:///{Path(s).as_posix()}"
    if s.startswith("sqlite:") and not s.startswith("sqlite+"):
        return "sqlite+aiosqlite:" + s[len("sqlite:") :]
    return s


class Tx:
    """One open transaction. Rows are read before `Database.transaction` returns, as plain dicts."""

    def __init__(self, db: Database, conn: AsyncConnection) -> None:
        self._db, self._conn = db, conn

    def run(self, stmt: Any) -> Any:
        return self._db.call(self._conn.execute(stmt))

    def rows(self, stmt: Any) -> list[dict[str, Any]]:
        return [dict(r) for r in self.run(stmt).mappings()]

    def tuples(self, stmt: Any) -> list[tuple[Any, ...]]:
        return [tuple(r) for r in self.run(stmt)]

    def scalar(self, stmt: Any) -> Any:
        return self.run(stmt).scalar()


class Database:
    def __init__(
        self, target: Any, metadata: MetaData, *, wal: bool = False, read_only: bool = False
    ) -> None:
        self.url = database_url(target, read_only)
        self._lock = threading.RLock()
        self._closed = False
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, name="state-db", daemon=True)
        self._thread.start()
        args: dict[str, Any] = {}
        if self.url.startswith("sqlite"):
            args["connect_args"] = {"timeout": 30, "uri": "uri=true" in self.url}
        self._engine = create_async_engine(self.url, **args)
        if not read_only:
            self.call(self._setup(metadata, wal))

    def call(self, aw: Coroutine[Any, Any, T]) -> T:
        return asyncio.run_coroutine_threadsafe(aw, self._loop).result()

    async def _setup(self, metadata: MetaData, wal: bool) -> None:
        async with self._engine.connect() as conn:
            conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
            if wal:
                await conn.exec_driver_sql("PRAGMA journal_mode=WAL")
        async with self._engine.begin() as conn:
            await conn.run_sync(metadata.create_all)

    async def _open(self) -> AsyncConnection:
        return await self._engine.connect()

    @contextmanager
    def transaction(self) -> Iterator[Tx]:
        with self._lock:
            conn = self.call(self._open())
            try:
                yield Tx(self, conn)
                self.call(conn.commit())
            except BaseException:
                self.call(conn.rollback())
                raise
            finally:
                self.call(conn.close())

    def close(self) -> None:
        if self._closed:  # closing twice is harmless, as with the former sqlite connection
            return
        self._closed = True
        self.call(self._engine.dispose())
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join()
