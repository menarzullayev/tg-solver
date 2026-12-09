"""The state database.

SQLite uses the synchronous pysqlite engine in the calling thread: an event-loop hop per read cost
about 1 ms. PostgreSQL and MySQL (policy python-dependencies.md) use the SQLAlchemy async engine
behind a sync facade on a private loop thread.

Either way one lock keeps one transaction at a time, as the former single sqlite connection did
(DECISION-006 T6), and each transaction commits or rolls back as a whole.
"""

import asyncio
import threading
from collections.abc import Coroutine, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, TypeVar

from sqlalchemy import Connection, MetaData, create_engine
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine
from sqlalchemy.pool import StaticPool

T = TypeVar("T")


def database_url(target: Any, read_only: bool = False) -> str:
    """A DATABASE_URL of any dialect, or a plain path, which means the SQLite file at that path.
    `read_only` opens an existing SQLite file without write access (reports and measurements)."""
    s = str(target)
    # the only SQLite driver is the synchronous pysqlite one: +aiosqlite (CI's form) runs as sqlite
    if s.startswith("sqlite+aiosqlite:"):
        s = "sqlite:" + s[len("sqlite+aiosqlite:") :]
    if "://" not in s:
        posix = Path(s).as_posix()
        return f"sqlite:///file:{posix}?mode=ro&uri=true" if read_only else f"sqlite:///{posix}"
    return s


def _is_sqlite(url: str) -> bool:
    return url.startswith("sqlite")


class Tx:
    """One open transaction. Rows are read before `Database.transaction` returns, as plain dicts."""

    def run(self, stmt: Any, params: Any = None) -> Any:
        raise NotImplementedError

    def raw(self, sql: str, params: Any = ()) -> Any:
        raise NotImplementedError

    def rows(self, stmt: Any, params: Any = None) -> list[dict[str, Any]]:
        return [dict(r) for r in self.run(stmt, params).mappings()]

    def tuples(self, stmt: Any) -> list[tuple[Any, ...]]:
        return [tuple(r) for r in self.run(stmt)]

    def scalar(self, stmt: Any, params: Any = None) -> Any:
        return self.run(stmt, params).scalar()


class SyncTx(Tx):
    def __init__(self, conn: Connection) -> None:
        self._conn = conn

    def run(self, stmt: Any, params: Any = None) -> Any:
        # prebuilt statements with bindparams are the fast path: see store.py
        return self._conn.execute(stmt, params)

    def raw(self, sql: str, params: Any = ()) -> Any:
        return self._conn.exec_driver_sql(sql, tuple(params))


class AsyncTx(Tx):
    def __init__(self, db: AsyncDatabase, conn: AsyncConnection) -> None:
        self._db, self._conn = db, conn

    def run(self, stmt: Any, params: Any = None) -> Any:
        return self._db.call(self._conn.execute(stmt, params))

    def raw(self, sql: str, params: Any = ()) -> Any:
        return self._db.call(self._conn.exec_driver_sql(sql, tuple(params)))


class Database:
    """Facade: `transaction()` yields a Tx; `close()` may be called twice."""

    def __init__(
        self, target: Any, metadata: MetaData, *, wal: bool = False, read_only: bool = False
    ) -> None:
        self.url = database_url(target, read_only)
        self._lock = threading.RLock()
        self._closed = False
        self._sqlite = _is_sqlite(self.url)
        if self._sqlite:
            args: dict[str, Any] = {"connect_args": {"timeout": 30, "check_same_thread": False}}
            if "uri=true" in self.url:
                args["connect_args"]["uri"] = True
            # one connection for the file: every transaction already holds self._lock
            self._engine = create_engine(self.url, poolclass=StaticPool, **args)
            if not read_only:
                self._setup_sync(metadata, wal)
        else:
            self._async = AsyncDatabase(self.url, metadata, wal=wal, read_only=read_only)

    def _setup_sync(self, metadata: MetaData, wal: bool) -> None:
        if wal:
            with self._engine.connect() as conn:
                conn.exec_driver_sql("PRAGMA journal_mode=WAL")
                conn.commit()
        metadata.create_all(self._engine)

    @contextmanager
    def transaction(self) -> Iterator[Tx]:
        if not self._sqlite:
            with self._async.transaction() as tx:
                yield tx
            return
        with self._lock, self._engine.begin() as conn:
            yield SyncTx(conn)

    def close(self) -> None:
        if self._closed:  # closing twice is harmless, as with the former sqlite connection
            return
        self._closed = True
        if self._sqlite:
            self._engine.dispose()
        else:
            self._async.close()


class AsyncDatabase:
    """SQLAlchemy async engine on a private event loop; a sync facade for the worker threads."""

    def __init__(
        self, url: str, metadata: MetaData, *, wal: bool = False, read_only: bool = False
    ) -> None:
        self.url = url
        self._lock = threading.RLock()
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, name="state-db", daemon=True)
        self._thread.start()
        self._engine = create_async_engine(url)
        if not read_only:
            self.call(self._setup(metadata, wal))

    def call(self, aw: Coroutine[Any, Any, T]) -> T:
        return asyncio.run_coroutine_threadsafe(aw, self._loop).result()

    async def _setup(self, metadata: MetaData, wal: bool) -> None:
        async with self._engine.begin() as conn:
            await conn.run_sync(metadata.create_all)

    async def _open(self) -> AsyncConnection:
        return await self._engine.connect()

    @contextmanager
    def transaction(self) -> Iterator[AsyncTx]:
        with self._lock:
            conn = self.call(self._open())
            try:
                yield AsyncTx(self, conn)
                self.call(conn.commit())
            except BaseException:
                self.call(conn.rollback())
                raise
            finally:
                self.call(conn.close())

    def close(self) -> None:
        self.call(self._engine.dispose())
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join()
