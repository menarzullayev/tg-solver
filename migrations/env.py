"""Alembic environment: the URL is DATABASE_URL (PostgreSQL, MySQL or a SQLite file URL)."""

import asyncio
import os

from alembic import context
from sqlalchemy import create_engine, pool
from sqlalchemy.ext.asyncio import async_engine_from_config

from tgsolver.shared.db import database_url

url = database_url(os.environ["DATABASE_URL"])  # sqlite+aiosqlite (CI) runs as pysqlite


def _run(connection) -> None:
    context.configure(connection=connection, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


async def _run_async() -> None:
    engine = async_engine_from_config(
        {"sqlalchemy.url": url}, prefix="sqlalchemy.", poolclass=pool.NullPool
    )
    async with engine.connect() as connection:
        await connection.run_sync(_run)
    await engine.dispose()


def run_migrations_online() -> None:
    if url.startswith("sqlite"):
        engine = create_engine(url, poolclass=pool.NullPool)
        with engine.connect() as connection:
            _run(connection)
        engine.dispose()
    else:
        asyncio.run(_run_async())


if context.is_offline_mode():
    raise SystemExit("offline mode is not used: run migrations against a live database")
run_migrations_online()
