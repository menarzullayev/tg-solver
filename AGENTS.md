# Working on tg-solver

Conventions for people and agents changing this repository. The runtime behaviour is in README.md.

## Code layout

- `tgsolver/` is the package; `tgsolver/modules/storage/infrastructure/store.py` owns the state tables (SQLAlchemy Core). Put SQL in
  `Store` (or the module's own Core tables); no raw SQL outside `tgsolver/` and `tests/rawsql.py`.
- `Service.process()` (`tgsolver/modules/solve/application/pipeline.py`) answers one request in stages:
  `intake.py` (gates, context, language and models, triage), `solving.py` (solve, polish, verify),
  `delivery.py` (reply or draft). What a stage needs of the request is in the per-call `Job`
  (`job.py`), never on the service: jobs of different chats run at the same time. Which gate keeps a
  reply out of the group is decided in `solve/domain/decision.py` (pure; table test).
- `tgsolver/shared/i18n.py` renders user-facing texts from `locales/<lang>/*.ftl`. Uzbek (`uz`) is the source
  and the language the bot answers in. LLM prompts (`prompts/`), log lines and model output are not
  user-facing texts and do not go into Fluent.
- `tgsolver/modules/runtime/infrastructure/`: `ops.py` (probes, Sentry, sops secrets) and `heartbeat.py`
  (Healthchecks.io). Each is off unless its environment variable is set; keep that default. Only the
  minute's `get_me` call always runs: its answer is the only proof `/ready` takes that Telegram is connected.
- Layers: `modules/<feature>/{domain,application,infrastructure,presentation}`. The import rules are the
  `[tool.importlinter]` contracts in `pyproject.toml`; a new dependency between two modules needs a line
  with its reason there. Check with `uv run --with import-linter==2.17 lint-imports --no-cache`.

## Rules

- **User-facing text**: a new reply or notice goes into a `.ftl` key in all three languages, and the
  Fluent key check (`fluent-check` in `.github/workflows/ci.yml`) must pass. When a text moves out of
  code, add a parity test that compares it with the old string.
- **Schema**: `0001` creates the state tables only when missing and never drops data. Change the
  schema with a new Alembic revision (`uv run alembic revision -m "..."`); never edit `0001`, and
  never make a downgrade drop a table that holds history.
- **Dialects**: keep SQL dialect-neutral (no `ON CONFLICT`, no `INSERT OR …`, no defaults or indexes on
  `TEXT` columns: MySQL rejects them). The CI sqlite leg runs with a `sqlite+aiosqlite` URL; it is
  normalized to the pysqlite driver in `tgsolver/shared/db.py`.
- **Secrets**: never commit a real `.env`, a decrypted secret or an encrypted `secrets/*.enc.json`.
  `secrets/secrets.example.json` holds empty placeholders only.
- **Live data**: do not read or change the live state (`state.db`, `config.json` in the production
  checkout, `~/.tg-solver`) when working on code. Tests use temporary files.

## Checks

```
uv sync --frozen --all-groups --all-extras
uv run ruff format --check . && uv run ruff check .
uv run mypy --strict tgsolver
uv run pytest -q
```

Database tests need `DATABASE_URL` set to a PostgreSQL or MySQL server; without it they skip.
