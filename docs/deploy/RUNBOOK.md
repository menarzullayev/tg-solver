# Deploy runbook: production SQLite and Alembic (0007 PR2c-3c)

Status: written 2026-12-09. NOT executed anywhere. No prod file was read or touched while writing it.
Branch `chore/0007-pr2c3c-alembic`, head `d0cf5af`, base master `d3ba5bd`. Merge is the orchestrator's call.

## Facts this runbook rests on

- The prod `state.db` predates Alembic: it has no `alembic_version` table.
- Migration `0001` (`migrations/versions/0001_state_tables.py`) runs `create_all(checkfirst=True)` for the
  store, retry and mirror metadata. It creates only missing tables and never drops or alters existing ones.
  Its `downgrade` is a no-op, so a rollback never removes data.
- Test `tests/test_migrations.py` covers this on a file with the master-91e5282 DDL (`OLD_SCHEMA` in
  `tests/test_store_old_schema.py`): upgrade keeps every row and adds `mirror`, `retry_queue`, `retry_meta`;
  downgrade drops nothing.
- The running bot already calls `create_all` at start (`Store.__init__`), so prod may already have the
  retry and mirror tables. The upgrade is then a no-op for tables plus creation of `alembic_version`.

## Decision: `upgrade head`, not `stamp`

- Do NOT run `alembic stamp 0001` on prod. `stamp` only writes the version row; if any table is missing,
  the schema would claim to be at head while lacking it.
- `alembic upgrade head` is idempotent here: it creates only what is missing, writes the version row, and
  keeps all data. Use it.

## Procedure (owner or deploy operator runs it; the bot is stopped while it runs)

1. Deploy the merged commit to the checkout that the service runs from (not a live working tree).
2. Stop the bot service (owner's call; do not restart it before step 7).
3. Back up the live file with the SQLite online-backup API (safe even if the file is not in use), then check it:

```powershell
$src = "<absolute path to prod state.db>"
$dst = "E:\backup\state-$(Get-Date -Format yyyyMMdd-HHmmss).db"
python -c "import sqlite3,sys; s=sqlite3.connect(sys.argv[1]); d=sqlite3.connect(sys.argv[2]); s.backup(d); d.close(); s.close()" $src $dst
python -c "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); print(c.execute('PRAGMA integrity_check').fetchone()[0])" $dst
Get-FileHash $dst -Algorithm SHA256
```

   Expected: integrity check prints `ok`. Keep the hash with the backup.

4. Rehearse on a COPY of the backup, never on the prod file:

```powershell
Copy-Item $dst "E:\scratch\tgs-prod-rehearsal.db"
$env:DATABASE_URL = "sqlite:///E:/scratch/tgs-prod-rehearsal.db"
uv run --no-sync alembic upgrade head
uv run --no-sync alembic current
uv run --no-sync alembic downgrade base
uv run --no-sync alembic upgrade head
```

   Expected: `alembic current` prints `0001 (head)`. Then compare the copy with the backup:
   - same table list before and after, plus `alembic_version`;
   - same row count per table (`SELECT COUNT(*)` for each table in `sqlite_master`), before and after;
   - `PRAGMA integrity_check` is `ok`.

5. Schema check against the master DDL, on the copy only: `OLD_SCHEMA` in `tests/test_store_old_schema.py`
   is the frozen shape of every live `state.db`. Compare the copy's `sqlite_master` table and column
   names with it (`PRAGMA table_info` per table). Any difference other than the added tables/columns from
   0001 is a STOP: do not upgrade prod.

6. Upgrade prod (bot still stopped):

```powershell
$env:DATABASE_URL = "sqlite:///<absolute path to prod state.db>"
uv run --no-sync alembic upgrade head
uv run --no-sync alembic current
```

   Expected: `0001 (head)`. Re-check row counts against the backup from step 3.

7. Start the bot. Smoke check: service starts, no schema error in its log, one normal message is handled,
   and row counts in `messages` keep growing.

## Rollback

- Stop the bot. Replace the prod file with the backup from step 3 (copy the verified file back in).
- Start the previous build. The old build ignores `alembic_version`, and `downgrade` is a no-op, so no
  data is lost either way. The restore is only needed if the new build breaks the bot.

## The release of the engineering standard (0007)

Not deployed by any pull request: a merge changes nothing on the machine that runs the service.

- Minimum commit: the merge commit of the pull request that adds this section. Earlier commits write
  `service.log` as JSON while the health check still reads the old text lines, so the alert for repeated
  infrastructure errors stays silent.
- The start command does not change: `pythonw -m tgsolver.service` from the checkout, as `run.ps1` and
  `install-autostart.ps1` write it. `prompts/`, `locales/` and `assets/` are read from the checkout, so a
  wheel alone is not enough.
- Dependencies: `uv sync --frozen` in the checkout before the start.
- Database: the procedure above (backup, rehearsal, `alembic upgrade head`).
- Environment, all optional: `TGS_PROBE_PORT`, `HC_PING_KEY`, `SENTRY_DSN`, `TGS_SECRETS_FILE`.
  `HC_PING_KEY` replaces `HEALTHCHECKS_PING_URL`, which is no longer read. After the first ping, set the
  check `tg-solver-service` to period 2 minutes and grace 3 minutes.
- New on every run: one `get_me` call a minute through the Telegram MCP server.
- `service.log` is JSON lines. Anything outside this repository that reads the old text lines must change.

## What this runbook does not cover

- Not run on prod: this is a rehearsal plan only. The rehearsal steps 4–5 are what a deploy operator runs.
- Assumes `E:\backup` exists and the bot's service name and checkout path are known to the owner.
- If `alembic current` does not report `0001 (head)` after step 6, stop and roll back (restore the backup).

## Secrets (sops, 0007 PR3b)

- `.sops.yaml` holds the public age recipient only. The private key stays with the owner.
- The real file is `secrets/<name>.enc.json`, created by the owner at deploy time with `sops --encrypt`
  using that recipient. It is never committed; `secrets/secrets.example.json` shows the keys.
- At start, `TGS_SECRETS_FILE=<path to that file>` makes the service decrypt it with `sops --decrypt`
  and fill each variable that is not already set (`HC_PING_KEY`, `SENTRY_DSN`). If sops
  fails, the service does not start. Unset, nothing is decrypted.
- Verify the setup on a copy, never on the live file: decrypt the copy, check the key names, and
  confirm that a value set in the environment wins over the file.
