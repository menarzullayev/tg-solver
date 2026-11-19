# DECISION-008: Messages API backend for llm.run (config `"llm": "api"`)

Date: 2026-11-19
Status: implemented and tested offline; NOT switched on (the live config keeps `claude -p`), blocked by the API account's credit
Owner's decision: use the existing working key instead of `claude -p` (its weekly limit ran low).

## What exists
- `tgsolver/llm_api.py`: official `anthropic` SDK (2.10.0), `client.messages.stream(...)`, structured outputs
  (`output_config.format` json_schema, schemas closed and stripped by `strict_schema`), `output_config.effort` from the stage
  guards, cached system prompt (`cache_control`), images as base64, no `temperature` / `thinking` / forced `tool_choice` (400 on the 5.5 models).
- Models: haiku -> `claude-haiku-5-5`, sonnet -> `claude-sonnet-5-5`, opus -> `claude-opus-5-5` (aliases in config stay as they are).
- Guards: `max_budget_usd` becomes a `max_tokens` cap; a DAILY ceiling `api_daily_budget_usd` (default 15, state in `api_spend.json`)
  raises "budget exceeded" (never retried); cost is computed from usage and booked into the usual `usage` table.
- Errors are worded for `retry.classify_error`: 429/5xx/overloaded/connection -> infra, timeout -> timeout, 401/403 and "credit balance
  is too low" -> permanent (new patterns in `retry.py`), refusal / cut answer / bad JSON -> content.
- Config: `"llm": "cli"` (default) | `"api"`, `"llm_fallback_cli": true` (run `claude -p` when the API call fails), `"api_key_file"`,
  `"api_daily_budget_usd"`. Key: env `TG_SOLVER_ANTHROPIC_API_KEY` or the user-only file `~/.tg-solver/anthropic_api_key` (never config.json).
- Tests: `tests/test_llm_api.py` (36, fake client; mutation: 4 + 1 + 1 fail).

## What the key turned out to be (measured 2026-11-19, values never printed)
- The key in `~/.claude/config.json` is LIVE (`GET /v1/models` 200) but its organisation is not "Narzullayev's Team" (not in that org's key
  list) and **its credit balance is zero**: every Messages request returns 400 "credit balance is too low". So nothing was switched on.
- "Narzullayev's Team" (Admin key from secrets.env works; the one in `Telegram/claude/.admin_key` is deactivated): keys evals, evals-2,
  saidmurod, anon-id-studio-local; spend of the last 7 days: $10.50 on 2026-11-13 only.

## To switch on
1. Add credit (console.anthropic.com > Billing) to the org that owns the key, or put another funded key in `~/.tg-solver/anthropic_api_key`.
2. One real call per schema (the 6 service schemas have not been accepted by the API yet: structured outputs compile each schema).
3. `config.json`: `"llm": "api"` (live file only), restart; rollback = remove the key.

Expected cost at the 2026-11-17 mix: about $7-12 per day (API prices); the daily ceiling stops it at $15 unless changed.
