# Integration of DECISION-006 into the live service (2026-11-17)

Wires the four merged modules (`retry`, `health`, `autofix`, `langcheck`) and the owner's decisions R1, R2, T1, T4, T6,
T7, T8 into `tgsolver/service.py` and `tgsolver/llm.py`. `config.json` is NOT edited: every new setting is read with
`cfg.get(key, default)`. Add a key to `config.json` only to override the default or to roll an item back.

## Settings

| Key (config.json) | Default | What it does | Roll back with |
|---|---|---|---|
| `llm_guards` | `true` | T1: pass `--effort` and `--max-budget-usd` by stage | `"llm_guards": false` |
| `effort` | `{solve: medium, solve_assumed: medium, verify: medium}` | `--effort` per stage (low, medium, high, xhigh, max) | `"effort": {"solve": "high"}` |
| `budget_usd` | `{triage 0.05, triage_text 0.05, solve 1.0, solve_assumed 1.0, verify 0.6, repair 0.3, lang_fix 0.3}` | `--max-budget-usd` per stage | override a stage, or `llm_guards: false` |
| `timeout_caps` | `{solve: 300, verify: 180}` | seconds; the timeout used is `min(timeouts.<stage>, cap)`; repair and assumed solve use the solve cap, lang_fix the verify cap | `"timeout_caps": {"solve": 900, "verify": 600}` |
| `retry_queue` | `true` | R1: persistent retry queue (`<data_dir>/retry.db`) | `"retry_queue": false` (in-memory attempts, as before) |
| `max_attempts` | `3` (config.json has 3) | content errors: tries before `failed` (sets `retry.CONTENT_MAX_ATTEMPTS`) | - |
| `health` | `true` | R2: `Monitor.tick` once per poll, alerts and the 09:00 report to `drafts_chat` | `"health": false` |
| `autofix` | `true` | T4: deterministic layout fix before the model repair | `"autofix": false` |
| `models.repair` | `"sonnet"` | T4: model of the repair calls (both lint repair and format repair) | `"models": {..., "repair": "opus"}` |
| `langcheck` | `true` | T7: directive in the user turn, `lint_language`, one `lang_fix` | `"langcheck": false` (directive back in the system prompt, `lint_reply` only) |
| `models.lang_fix` | `"sonnet"` | T7: model of the language rewrite | set another model |
| `languages` | `{"Alg_Matan": "ru"}` | unchanged: a forced language per group; it overrides what the person wrote | - |
| `workers` | `2` | T6: parallel jobs of different groups | `"workers": 1` (everything runs in the main loop, as before) |
| `assume_and_state` | `true` | T8: assume-and-state posted to the group | `"assume_and_state": false` |
| `max_assumed_per_hour` | `max_questions_per_hour` (3) | T8: assumed posts per chat per hour | lower it, or switch T8 off |

## What each change does

**T1 run-away guards** (`llm.py`, `Service.guards/timeout/ask`). `claude` 2.1.318 supports both flags (`claude --help`;
`--max-budget-usd` only with `--print`, which we use). A budget stop returns a result with
`subtype: error_max_budget_usd`; `llm.run` raises `LLMError("<model>: budget exceeded (...)")`; a timeout raises
`LLMError("<model>: timeout after Ns")`. Both match `retry.PATTERNS` as `infra`. The usage of a stopped call is still booked.
Unknown efforts are refused (the CLI would silently ignore them).

**R1 retry queue** (`Service.job_failed/run_job/due_jobs/stale_summary`). A job that raises is classified:
`infra` retries after 1, 3, 10, 30 min, then every 30 min, up to 2 h from the first failure, then `stale`
(`store.finish(..., "stale")`, reaction removed); `content` keeps the old 3 tries then `failed` (+ the owner's failure
notice); `permanent` (e.g. "message not found") is dropped at once. A pending request stays `new` and `cycle` skips it
until due. The age gate (`max_age_minutes`, 180) does not apply to a request waiting in the queue, so infra retries live
the full 2 h. `retry.summary_for_stale` runs every cycle and sends at most one counts-only message per hour to
`drafts_chat`. Success marks every message of the batch done in the queue. The queue is opened per operation (no open
handle). Behaviour change: a missing `.solve` target is now dropped on the first try instead of after 3.

**R2 health** (`Service.health_tick`, `main`). `main()` creates `health.Monitor(data_dir, state.db, drafts_chat)`; the loop
calls `health_tick()` after every cycle inside try/except (a failing tick or send is logged, never breaks the loop; an
unsent alert is retried by the monitor on its next check). `stop.ps1` appends the stop record to
`~/.tg-solver/planned-stops.jsonl` so a stop on purpose is not an "unplanned restart". Daily report at 09:00 Asia/Tashkent
is the module's. The messages go out through `Service.send` to `drafts_chat` (the same call as the other owner notices).

**T4 autofix** (`process`). After the solve: `lint_reply` -> `autofix.autofix` -> re-lint -> model repair only if
problems remain. An autofix that would raise the problem count is discarded. Counters (`lint_failed_before`,
`fixed_by_autofix`, `still_failing`, `repair_called`, `repair_fixed`, `replies_linted`) are in `Service.counters`, logged
as `autofix_stats {...}` and `counters ...` for each reply, and kept in the job trace (`trace["autofix"]`). Repair uses
`models.repair` (default sonnet), budget 0.3. Handwritten pages are tested on autofixed output (`$$...$$` pieces).

**T7 langcheck** (`process`). The reply language is `langcheck.resolve_language(languages[chat], asker texts)`: a forced
`languages` value wins, otherwise the asker's script, otherwise no expectation. The directive (plus the old Russian
`WRITE_IN` paragraph for forced-ru groups) is appended to the user turn of solve (and of the repair calls); the system
prompt is identical for every language. `CHECK_IN` for verify is unchanged. Before lint: `lint_language` -> one Sonnet
`lang_fix` -> re-lint; if it still fails (or the call fails) the reply becomes a draft (`javob tili/yozuvi mos emas`).
`self.lang` counters are logged each reply as `langcheck k=v ...`. Behaviour change: an asker who writes Russian or
English in an ordinary group now gets that language (before: always Uzbek), as the module's recipe intends.

**T6 two workers** (`cycle`, `dispatch`, `run_jobs`, `post`). With `workers >= 2` one thread per chat runs that chat's
jobs serially (commands first, then batches by message id); different chats run in parallel (pool of `workers`). `cycle()`
returns at once in the service loop (`cycle(wait=False)`), so the next poll is not held up by a slow solve; a chat that
still has a running thread is skipped until it ends. `cycle()` (default `wait=True`, used by `--once` and the tests) waits.
Saved Messages (`me`) commands run in the main thread. Every send, delete and reaction takes `tg_lock`; `send_gap_seconds`
is waited outside the lock. Shared state:

| Shared object | Made safe by |
|---|---|
| `store.db` (sqlite) | `store.LockedDB`: one connection, one lock, rows fetched under the lock; `finish`/`record_sent` hold the lock for their whole transaction |
| `McpClient` | per-request reply queues keyed by id, write lock, connection object per `start()`; `close()` wakes every waiter with "server closed the connection" |
| `llm.last_usage` | per-thread `llm.usage_here()`; the global is kept only for `product.py` and `tools/` |
| matplotlib/PIL, `handwrite.FALLBACKS`, `stats.render` | SERIALISED: `render_lock` around `draw`, `handwritten_pages`, `handwrite.combine`, `stats.render` (their module state is not thread-safe) |
| `Service.last_fallbacks` | thread-local |
| `self.rt` (Runtime) | NOT locked: written only by owner commands (run in the main thread for `me`, in the chat's thread for group commands), plain attribute/dict reads elsewhere. A concurrent `.add`/`.remove` while a poll iterates `rt.chats` can raise once; the cycle's try/except retries on the next poll |
| `self.tg.close()` after an `McpError` | kept as before; with several workers it also fails the other in-flight Telegram calls, which the retry queue then retries as infra |

**T8 assume-and-state** (`Service.assume_and_state`, `process`, `prompts/solve.md`). When solve returns
`need_clarification` for a `task` in a live chat (not a replay, not a check, no earlier answer of ours, photos not gone),
one more solve call (`solve_assumed`, same model, effort and budget as solve) appends the directive: choose the most
plausible reading, put `**Taxmin.** ...` as the first line, solve fully. The result must be `solved` and start with
`**Taxmin.`; it then goes through lint, language check, verify (the checker is told about the Taxmin line) and every gate.
Posted: outcome `replied_assumed`, counter `assumed_posted`. If the call fails, the cap is reached, or the line is
missing: today's behaviour (a question to the person, or `draft_need_clarification`). If verify or a gate rejects the
assumed answer: a draft with the reason prefixed `taxmin bilan yechildi:` (outcome `draft`; no question is asked after
the extra spend). A repair that loses the Taxmin line also drafts. Hourly cap per chat: `max_assumed_per_hour`
(default `max_questions_per_hour`), counted from `jobs` rows with outcome `replied_assumed`. Counters:
`assumed_tried`, `assumed_posted`, `assumed_failed`, `assumed_capped`. `stats` and `.status` count `replied_assumed` as replies.

## Tests

`tests/test_runaway_guards.py` (T1), `test_retry_wiring.py` (R1), `test_health_wiring.py` (R2),
`test_autofix_wiring.py` (T4), `test_language.py` + `test_langcheck_wiring.py` (T7), `test_workers.py` (T6),
`test_assume_and_state.py` (T8), shared fakes in `tests/wiring.py`. `tests/conftest.py` now gives every test the committed
`config.json` (`git show HEAD:config.json`), so uncommitted edits of the live file (drafts_chat, groups) no longer break
the guard tests. Run: `python -m pytest tests -q -p no:cacheprovider`.

## Not verified here

Nothing was sent to Telegram and no real model was called in tests. The real `claude` was called once, with a $0.0001
budget, only to read the shape of a budget-stop result. Live behaviour of two workers against the real shared MCP
server (`mcp_share.py`) is untested: watch FloodWait counts and `retry_scheduled` / `job_failed_*` counters after the
restart. The service must be restarted by the owner to load this change.

## Retry limits by error class (updated 2026-11-17)
| Class | Examples | Behaviour |
|---|---|---|
| infra | MCP/Telegram transport (server closed the connection, GEN-TIMEOUT, rate limit, not readable) | retry 1, 3, 10, 30 min, then every 30 min, stale after 2 h (one hourly summary) |
| timeout | a `claude -p` call hit its own limit (`<model>: timeout after Ns`) | ONE retry after 180 s (`retry.LLM_TIMEOUT_DELAY`), then dropped + reported once (`retry.LLM_TIMEOUT_MAX_ATTEMPTS = 2`) |
| budget | `--max-budget-usd` reached | never retried, dropped at once, reported once |
| content | the model returned no usable answer | `max_attempts` (3) tries, then draft |
| permanent | chat/message gone | dropped at once |

## Solver policy C (owner's decision 2026-11-17, after M1)
`models.solve = "sonnet"`, `models.escalate = "opus"`, `models.verify = "opus"` (config.json, live, uncommitted like the owner's other edits).
The first pass is sonnet (effort medium); if the opus checker does not confirm it (verdict not `correct`, or the statement does not match;
a format-only complaint does not count), or sonnet returns `cannot_solve`, the SAME request is run again from the start with opus
(`Service.process(..., solve_model=escalate, escalated=True)`; the second pass never escalates again). One job row is written, by the pass
that finishes it; every call of both passes is booked in `usage`. Counters: `escalated_unconfirmed`, `escalated_cannot_solve`.
Roll back: set `"solve": "opus"` and delete `"escalate"` (no restart needed beyond the usual one). M1 numbers: reference match 78% vs 86%
(math 5/15 vs 8/15), cost -34%; watch the escalation rate and the owner's `.undo`/`.fix` per subject.
