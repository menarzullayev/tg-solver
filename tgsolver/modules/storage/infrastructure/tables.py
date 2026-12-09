"""Persistence model of the bot state (state.db), shared by the storage adapter and the readers.

Table and column names are the live state.db ones: an old file keeps working. Moved from
store.py (0007 L3 PR E) with no change to a definition, so CREATE statements stay identical.
"""

from sqlalchemy import Column, Float, Integer, MetaData, String, Table, Text

metadata = MetaData()

# Table and column names are the live state.db ones: an old file keeps working.
# Alembic 0001 creates only what is missing (0008.43).
messages = Table(
    "messages",
    metadata,
    Column("chat", String(255), primary_key=True),
    Column("id", Integer, primary_key=True, autoincrement=False),
    Column("sender_id", Integer),
    Column("sender", Text),
    Column("ts", Float),
    Column("text", Text),
    Column("media", Text),
    Column("reply_to", Integer),
    Column("status", Text),
)
sent = Table(
    "sent",
    metadata,
    Column("chat", String(255), primary_key=True),
    Column("msg_id", Integer, primary_key=True, autoincrement=False),
    Column("first_id", Integer),
    Column("kind", String(64)),
    Column("origin_chat", Text),
    Column("target_id", Integer),
    Column("batch_ids", Text),
    Column("text", Text),
    Column("figure", Text),
    Column("created", Float),
    Column("deleted", Integer, server_default="0"),
)
jobs = Table(
    "jobs",
    metadata,
    Column("job", Integer, primary_key=True),
    Column("chat", Text),
    Column("sender_id", Integer),
    Column("msg_ids", Text),
    Column("created", Float),
    Column("outcome", Text),
    Column("detail", Text),
    Column("answer", Text),
    sqlite_autoincrement=True,
)
usage = Table(
    "usage",
    metadata,
    Column("ts", Float),
    Column("chat", Text),
    Column("msg_id", Integer),
    Column("stage", Text),
    Column("model", Text),
    Column("input", Integer),
    Column("cache_create", Integer),
    Column("cache_read", Integer),
    Column("output", Integer),
    Column("cost", Float),
)
dm_out = Table(
    "dm_out",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("ts", Float),
    Column("group_chat", Text),
    Column("task_msg", Integer),
    Column("asker_id", Integer),
    Column("answer_ids", Text),
    Column("dm_ids", Text),
    Column("status", Text),
    Column("error", Text),
    sqlite_autoincrement=True,
)
health_alerts = Table(
    "health_alerts",
    metadata,
    Column("type", String(255), primary_key=True),
    Column("first_seen", Float),
    Column("last_sent", Float),
    Column("state", Text),
)
survival = Table(
    "survival",
    metadata,
    Column("chat", String(255), primary_key=True),
    Column("msg_id", Integer, primary_key=True, autoincrement=False),
    Column("checked", Float),
    Column("alive", Integer),
)
dm_optout = Table(
    "dm_optout",
    metadata,
    Column("user_id", Integer, primary_key=True, autoincrement=False),
    Column("ts", Float),
    Column("reason", Text),
    Column("text", Text),
)
