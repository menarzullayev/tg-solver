# DECISION-016: tg-solver goes back from the Messages API to `claude -p` (2026-11-24)

Supersedes the switch of DECISION-008 (2026-11-19 23:37, `"llm": "api"`).

## Decision
The owner asked for tg-solver to use `claude -p` (the Claude subscription) again instead of the API key.
Change: `config.json` `"llm": "api"` -> `"llm": "cli"` (config.json stays uncommitted; backup of the previous file:
`~/.tg-solver/config.json.bak-20261124-before-cli`). Service restarted 2026-11-24 04:23 (pid 31984).
Nothing else was changed: `llm_api.py`, the API key file and `api_daily_budget_usd` stay in place, so going back is one line.

## Verified before the restart
- `claude -p` in a clean environment (no `ANTHROPIC_*`/`CLAUDE_*` variables) answers; the init event shows `apiKeySource: none` (subscription login).
- The real code path `llm.run` (mode cli) with the real system prompt (34 349 characters, passed by `--system-prompt-file`) and the full `SOLVE_SCHEMA` returned a valid `solved` result in 5 s.

## Why the API was chosen on 2026-11-19, and what it means now
- The reason then: the weekly limit of `claude -p` was too small. The owner chose to move the load to an API key.
- Measured 2026-11-24 04:22: seven-day utilisation 52 %, window resets 2026-11-27 22:00; the account's overage status is `allowed` (not in use at the time).
- tg-solver on the API cost about 6.6 USD/day over the last 5 days (7-9 USD on full days). The same load now draws on the subscription shared with the owner's interactive Claude Code sessions.

## Risks and how to watch them
- The weekly limit can run out earlier than 2026-11-27. When it does, `claude -p` fails and tg-solver stops answering (health alert `rate_limit` exists); if overage billing is enabled on the account, the calls may become paid. Check overage settings in the account before relying on this.
- Watch: seven-day utilisation after one day of live traffic (compare with 52 % at the switch), the `rate_limit` health alerts, and answer delay (the CLI path was slower than the API).
- There is no automatic fallback from the CLI to the API (only the reverse exists: `llm_fallback_cli`). Adding `llm_fallback_api` is the obvious next step if the limit becomes a problem; not done, not requested.

## Revert
`config.json`: `"llm": "api"`, then `.\stop.ps1` and `schtasks /run /tn tg-solver`.
