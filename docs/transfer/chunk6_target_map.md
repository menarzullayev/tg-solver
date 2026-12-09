# Chunk 6: map of Repo B (tg-solver), the transfer target

Read-only analysis, 2026-11-17. All line numbers are in `D:\Linux\Projects\tg-solver\tgsolver\service.py` unless a file is named.
Numbers come from code, `config.json`, `docs/STATS_2026-11-17.md` and aggregate queries on `~/.tg-solver/state.db` (usage, jobs) and counts in `service.log`. No message text was read. Token sizes marked EST are chars/4, not measured.

## 1. End-to-end flow

```
Telegram group / DM / Saved Messages
  |  watch.Watcher.due() (watch.py:46)  wait_for_events long-poll 15 s (poll_seconds); full sweep every 300 s (full_sweep_seconds)
  v
Service.poll()                                   service.py:449
  fetch(chat, 50) via list_messages (193); widen to 200 if gap (468)
  store.add() INSERT OR IGNORE into messages        store.py:69
  status set at insert (500-501):
     cmd    owner dot-command (is_cmd, 491)
     me     own account / Saved
     done   bot sender (BOT_SENDER 63), small talk (is_small_talk 78, 494), channel sender id<0 (497), owner busy in DM (499)
     None -> 'new'  (store.add default)
  first run / pre-.add history: status done/me, never answered (482-486)
  v
Service.cycle()                                  service.py:509
  commands first (511), run even when paused
  store.ready_batches(settle_seconds=30)           store.py:84  groups 'new' rows by (chat, sender_id); batch ready when the sender was quiet >= 30 s
  blocked sender -> finish "blocked" (514)
  jobs run SEQUENTIALLY in this loop (518)   [one slow solve blocks every other job and the next poll]
  v
Service.process(batch)                           service.py:786
  gates before any model call (807-811): age > max_age_minutes(180)*60 -> "stale"; answered_by_me -> "skipped_answered"
  our question answered -> merge original request rows (814-823)
  CONTEXT (825-866):
     context = store.context(chat, min(ids), context_messages=15)       (store.py:251, text from sqlite, not Telegram)
     photo_rows = sender's own images in context within context_image_minutes=30 of the newest NEW message + NEW images (826-828)
     + "targets": images of messages the batch replies to, and of our earlier answer chains (thread_of), regardless of age (831-842)
     cap max_images=8: targets first, then newest context photos (845-848); each downloaded via download() (233), NoMediaError -> gone[]
     all photos gone and no text -> outcome "deleted" (855-857)
     DM only: group_task_context() (706): up to 2 own group answers of the last 24 h + their photo (if room)
     earlier = store.replies_about(...)  last 3 earlier answers, 6000 chars each, passed to solve/verify (863-866)
  TRIAGE (874-884):
     text-only NEW batch + author has context photos + not forced -> "triage_text" (haiku) with NO images and FIRST_LOOK_NOTE (876);
        kind != needs_image -> accepted (879)
     else "triage" (haiku) with all images (882)
     kind "none" -> done("ignored") unless forced/asked (885-888)
  target = triage.reply_to_id if in ids else ids[0] (889)
  reaction accepted (894-896): task, live chat, group (not DM) -> reactions.accept (reactions.py:76)
  SOLVE (898)  opus, prompt solve.md + format.md + figure.md (+ WRITE_IN ru), schema SOLVE_SCHEMA, all images
     figures drawn from spec in code (904 -> draw() 171 -> figure.render); only when status == solved
     status solution_is_correct (905): empty message or mode != check -> "checked_ok"; else confirm() (1029) = own verify + gates, plain-text "To'g'ri"
     status need_clarification/cannot_solve (911):
        photos gone & not forced -> "deleted" (912)
        task + need_clarification + clean_question + live + no earlier + < max_questions_per_hour(3)/h -> ask_person (917-923) -> "asked"
        else draft "draft_<status>" (926-928)
  LINT (930): lint.lint_reply(message, language)  (lint.py:208)  problems -> REPAIR call (932), re-lint (941)
  VERIFY (943) opus, verify.md (+CHECK_IN ru), VERIFY_SCHEMA; sees task images + the posted figures as last images
     figure_ok false -> drop bad figures only (950-953)
  CODE CHECKS (955-957): chem.check, arith.check + bio.check  (warnings, do not stop)
  format-only repair (972-985): verdict incorrect + issue_kind "format" + statement_matches -> REPAIR call (974), verdict forced "correct"
  GATES, one elif chain, FIRST match wins (986-1006), any reason -> draft:
     1 drawing_only and no figure left            (986)
     2 statement_matches false                    (989)
     3 disputed and thread_answers > max_rechecks(3), not forced   (991)
     4 earlier answers, contradicts_earlier, not disputed, not forced (994)
     5 verdict != correct                         (997)
     6 confidence < rt.min_confidence (0.5; runtime.json, `.conf`)  (999)
     7 lint problems after repair                 (1001)
     8 to_saved (replay)                          (1003)
     9 chat not live                             (1005)
     warnings only (chem, calc, reading): 964-968; appended as quote when no reason (1009-1010), merged into draft reason otherwise (1011-1012)
  place_figures (1008), with_note AI disclosure (1013-1014)
  reason -> draft() (438): Saved Messages card + answer, store.record_sent kind "draft", send_files; outcome "draft"
  no reason -> send_answer() (323) -> outcome "replied"
v
RENDER + SEND  send_answer (323)
  handwritten_pages() (304) -> handwrite.render (handwrite.py:702); failure -> [] (never blocks)
  pages_only chats (336): pages only, albums via send_pages_only (369); raw-LaTeX fallback -> UnrenderedPagesError -> draft (1021-1024)
  else: recent block (links_ok groups only), short_answer when pages inline (348), carousel + rich message via send() (254) -> post() (283, send_gap_seconds)
     pages beyond MAX_RICH_PHOTOS=10 follow via send_pages (396); carousel failure -> text only retry (359-364)
  store.record_sent kind "reply" (1025); send_files (DXF, 294)
v
done() (795): jobs/<chat>_<lastid>.json trace file, store.finish -> jobs row + messages status done; reactions.finish: thumbs-up ladder if replied/confirmed else remove_reaction (803-806)
```

Other entry points: `.solve` (cmd_solve 648, forced=True), `.fix` (607), `.send` (630, draft to group), `.undo` (621); all go through `process(forced=True)`.
`forced` skips: age, answered, "none" triage, contradicts_earlier, repeated-dispute gates (807, 887, 991, 994).
Separate pipeline: `tgsolver/product.py:48 solve_task` (Oliy Matematika bot): solve, lint-repair, verify, chem/arith/bio/reading. No triage, no confirm, no contradiction or dispute gates, own `MIN_CONFIDENCE`.

## 2. Every model call

Common transport: `llm.run` (llm.py:36). One subprocess `claude -p` per call, stdin stream-json (image blocks base64 + text), `--tools ""`, empty MCP, `--setting-sources ""`, `--json-schema <schema>`, `--system-prompt-file <tmp>` (llm.py:46-62). Output read from the `result` event: `structured_output` dict. No `--effort`, `--max-budget-usd`, `--max-turns`, `--fallback-model` flag (llm.py:46-57). Retries inside llm.run: none. Timeout: `subprocess.run(timeout=)`, raises LLMError (llm.py:67). Wrapper `Service.ask` (777) records usage even on failure (783-784) into `usage` (store.py:19, add_usage 53).

| Stage (usage.stage) | Model (config) | Prompt (system) | Schema | Timeout | Images | Call site |
|---|---|---|---|---|---|---|
| triage_text | haiku | triage.md + FIRST_LOOK_NOTE | FIRST_LOOK_SCHEMA (kind adds needs_image) | 180 | none | 876 |
| triage | haiku | triage.md | TRIAGE_SCHEMA (kind, reason, reply_to_id, summary) | 180 | up to 8 | 882 |
| solve | opus | solve.md with `{format}` = format.md + figure.md (+ ru block) | SOLVE_SCHEMA (status, problem_statement, final_answer, message, confidence, figures[], reading_changed, disputed, drawing_only, question) | 900 | up to 8 | 898 |
| repair (lint) | opus (models.solve) | inline string + format.md + figure.md | REPAIR_SCHEMA (message) | 900 (timeouts.solve) | none | 932 |
| repair (checker format) | opus (models.solve) | inline string + fmt | REPAIR_SCHEMA | 900 | none | 974 |
| verify | opus | verify.md (+ CHECK_IN ru) | VERIFY_SCHEMA (verdict, independent_answer, issues, figure_ok, bad_figures, statement_matches, contradicts_earlier, issue_kind) | 600 | task images + posted figures | 943 |
| verify (confirm mode) | opus | verify.md | VERIFY_SCHEMA | 600 | task images | 1033 |
| exp_verify | sonnet | tools/ eval only (not in service) | | | | tools/draft_eval.py, verify_eval.py |

`prompts/verify_blind.md` (601 chars) is NOT used by the service; only by `tools/draft_eval.py:142` and `tools/verify_eval.py:304`.

What is sent each time (user text): solve = `<chat>` block (15 context + NEW rows: id, HH:MM, who, reply-to, plain text, `[image N]`/`[ANSWERED..]` marks) + group_block (DM) + `Mode`, triage summary hint, owner note, up to 3 earlier answers (898-901). Verify = the same chat + the solution text, `Task as read`, `Final answer`, figures note (943-948). Repair = lint problems or checker issues + problem_statement + message, no chat, no images.

System prompt size (file chars; EST tokens = chars/4):
- triage.md 3,108 chars, about 0.8K tokens EST
- verify.md 5,074, about 1.3K EST
- solve.md 10,955 + format.md 6,005 + figure.md 10,124 = 27,084 chars, about 6.8K EST (+ru block for Alg_Matan)
- repair: about 190 chars + format.md + figure.md = about 4K EST

Measured per-call tokens (usage table, averages over calls since 2026-11-05; "input" is about 2 on every row, so everything is billed through cache):

| stage | calls | avg cache_create | avg cache_read | avg output | total $ | avg $ |
|---|---|---|---|---|---|---|
| solve | 544 | 6,417 | 11,055 | 4,308 | 76.00 | 0.1397 |
| verify | 431 | 7,590 | 1,823 | 1,335 | 37.84 | 0.0878 |
| repair | 61 | 7,566 | 2,242 | 3,204 | 7.63 | 0.1251 |
| triage | 4,559 | 2,300 | 1,507 | 352 | (STATS: 2.97 for 4,557) | 0.0007 |
| triage_text | 895 | 2,113 | 1,543 | 395 | 0.57 | 0.0006 |

Total $126.93 over 11.9 days (STATS section 6); solve+verify+repair on Opus = 97.2%; triage = 2.8%.
Usage row = (ts, chat, msg_id = last id of batch, stage, model, input, cache_create, cache_read, output, cost = `total_cost_usd`) (store.py:54-56). One row per call, also written on failures that returned a result. Rows of calls that time out are lost (usage is set only after a `result` line, llm.py:84-87).
Caching: no explicit cache control; the CLI's own prompt cache (cache_create/cache_read). `--setting-sources ""` removes the CLAUDE.md/memory load (llm.py:50-51, comment says about 5000 tokens). Even triage has about 3.8K tokens per call, so the CLI's fixed base is large relative to triage.md.

## 3. Config knobs (`config.json`, defaults from `cfg.get`)

Timing / watching
- `poll_seconds` 15: event wait length, and sleep between cycles when events are off or after a failure (service.py:1168; watch.py:19)
- `full_sweep_seconds` 300: read every chat even without events
- `events` (default true): use wait_for_events
- `settle_seconds` 30: a sender must be quiet this long before a batch is processed (store.ready_batches)
- `watch_folder` "Ilm-fan", `chats` [] (seed; runtime list lives in runtime.json), `watch_dms` true, `dm_ignore` [5404356520]; DM tuning with code defaults only: `dm_scan_seconds` 60, `dm_contacts_seconds` 600, `dm_grace_seconds` 600, `dm_owner_quiet_seconds` 1800, `dm_group_context_hours` 24
- `mirror` [], `mirror_seconds` 20 (+ `mirror_full_seconds` 600, `mirror_events` true by default)

Context and triage
- `context_messages` 15: rows of history put in the chat block (825)
- `context_image_minutes` 30: how far back the author's own photos count (826)
- `max_images` 8: photo cap for triage/solve/verify (845, 848)

Gates and limits
- `min_confidence` 0.5 (seed; runtime copy in runtime.json, `.conf` command)
- `max_age_minutes` 180: older batch -> "stale" (808)
- `max_attempts` 3: failures before "failed" (529)
- `max_questions_per_hour` 3: clarification questions per chat per hour (920)
- `max_rechecks` 3 (code default, not in config.json): dispute re-checks per answer (991)
- `live` true, per-chat live flag in runtime.json; `drafts_chat` -1004296540422 (draft destination; code default "me")
- `delete_command` true: remove owner's `.solve` message

Models
- `models` {triage: haiku, solve: opus, verify: opus}; repair reuses `models.solve`
- `timeouts` {triage 180, solve 900, verify 600}; repair reuses `timeouts.solve`

Output / rendering
- `handwrite` true, `page_layout` (code default a4), `page_signature`, `combine_pages` true (default), `pages_only` list of 10 chats (albums, no rich text), `short_answers` true (default), `recent_block` true (default), `links_ok` list of 5, `ai_note` true (default), `languages` {"Alg_Matan": "ru"}, `send_gap_seconds` {"kimyodan_masalalar_guruh": 6}
- `reactions` true

Housekeeping: `keep_pages_hours` 24, `keep_media_hours` 24 (housekeeping.py:14, hourly Pruner)
Identity: `my_user_id`, `owner_ids`, `mcp_server`, `data_dir`.
Hard-coded constants worth noting: MAX_FIGURES 4 (60), MAX_RICH_PHOTOS 10 (61), COMMAND_NEIGHBOUR_SECONDS 180 (85), MAX_NOTE_CHARS 500, earlier answers kept 3 x 6000 chars (865), lint limits (lint.py:8-19), TELEGRAM_LIMIT 20000.

## 4. Failure handling

| Error class / condition | Where | Action |
|---|---|---|
| Any exception in a job (LLMError, McpError, bug) | cycle 520-534 | `attempts[key]` +1 (in-memory, key = (chat, last id)); batch stays 'new' and is retried next cycle; at >= max_attempts (3) -> `store.finish(..., "failed", str(e))`, reaction removed, `report_failure` to Saved Messages (695). No backoff between attempts beyond the cycle pause. Counter is lost on restart. Retry re-runs triage and everything earlier (no stage cache). |
| LLMError: timeout, no result, is_error, non-dict structured_output | llm.py:67, 83, 88 | raised, counted as above. Stderr trimmed to 300 chars. |
| McpError | cycle 527-528 | counted, plus `tg.close()` (reconnect next call). Cycle-level McpError at main 1150. |
| Age > 180 min | 808 | outcome `stale`, no model call (not for forced) |
| Already answered by owner | 810 | `skipped_answered` |
| Triage "none" | 885 | `ignored` (85.9% of jobs); forced/answers-our-question flips to task |
| Photos removed from group | 851-858, 912 | all gone and no text -> `deleted`; part gone -> solve without them; need_clarification/cannot_solve with gone photos -> `deleted` |
| need_clarification (task, live, no earlier, < 3/h, clean question) | 917-923 | plain question posted, outcome `asked`; the reply to it is merged back into the task (814) |
| need_clarification / cannot_solve otherwise | 926-928 | draft, outcome `draft_need_clarification` / `draft_cannot_solve` |
| solution_is_correct | 905-910 | `checked_ok` (silent) or confirm() |
| Lint problems | 930-941 | one Opus repair; still failing -> gate 7 draft |
| Checker `incorrect` with issue_kind format and statement_matches | 972-985 | one Opus repair, verdict forced correct, posted |
| Checker incorrect/unsure otherwise, statement mismatch, contradiction, repeated dispute, low confidence | 986-1006 | draft (reason text in Uzbek) |
| chem / calc / reading_changed | 963-968 | answer still posted with warning quote (DECISION-004, -005); reason merged if another gate drafts |
| Bad figure | 950-953, 186-189 | figure dropped; a failed render is skipped, never blocks; drawing_only with no figure -> draft |
| Handwritten page render error | 319-321 | [] (answer goes without pages) |
| Pages-only chat, formula drawn as plain text | 337-338, 1021 | UnrenderedPagesError -> draft |
| Rich send with pages fails | 359-364 | resend without pages; pages follow separately; carousel failure -> album |
| `res.sent is not True` | 275-276 | McpError -> job attempt |
| Download unreadable (elevated server) / NoMediaError | 242-251 | file dropped, McpError (job retry). The 22 `failed` jobs by detail prefix: 10 unreadable-file, 4 download-missing, 3 WinError, 2 send_rich_message error, 1 haiku timeout, 1 pages not sent, 1 other |
| Group access lost | 202-231 | chat removed from runtime list, owner told |
| Reaction errors | reactions.py | logged only, never block |
| Event watch errors | watch.py:56-80 | read every chat, sleep, continue |
| Process crash / kill | lifecycle.py | run.json heartbeat, next start reports how the previous run ended; crash.log (faulthandler) |

Counts: STATS section 2 (5,888 jobs): replied 471, ignored 5,057, stale 123, skipped_answered 40, draft_need_clarification 40, draft 40, checked_ok 39, asked 26, draft_cannot_solve 23, failed 22, deleted 6, confirmed 1.

## 5. Pain points visible in code and data

1. Single-threaded sequential jobs (cycle loop 518): one solve/verify (up to 900 + 600 s) blocks the next job and the next `poll()` for every other chat. Measured delay from the last group message to the posted answer: median 108 s, p90 314 s, p95 980 s, max 10,423 s (STATS section 5).
2. No cost or effort control in llm.py:46-57: no `--effort`, no `--max-budget-usd`, no `--max-turns`. Solve averages 4,308 output tokens; Opus carries 97.2% of $126.93 (about $10.68/day, API-equivalent).
3. Timeouts: solve 900 s, verify 600 s. In the retained logs (`service.log` + `.1`, 2 MB each, oldest line 2026-11-12) the only "timeout after" lines are 9 haiku 180 s (triage); no Opus timeout lines in that window. A timed-out call leaves no usage row.
4. Opus used for repair: 61 repairs (11.2% of solves), $7.63, avg $0.125 each, for a layout-only task (the repair prompt says "change layout only"); it reuses `models.solve` and `timeouts.solve`.
5. Retry waste: a failed attempt re-runs triage and every earlier stage; attempts are in memory only. 80 "batch failed" lines in retained logs; most are environmental (elevated-server unreadable file, WinError, send failures), not model errors.
6. Triage volume: 5,452 triage calls (4,557 + 895) for 831 actionable jobs (14.1%); small cost ($3.54 = 2.8%) but about 3.8K tokens per call, of which triage.md is about 0.8K (EST). A cheap pre-filter exists (is_small_talk, 78) and was deliberately kept conservative (comment at 64-65).
7. Photos and handwritten pages are deleted after 24 h (`keep_media_hours` 24, `keep_pages_hours` 24): a replay re-downloads from Telegram only if the message still exists; DECISION-004 skipped drafts whose photos were no longer cached. `jobs/*.json` traces and `sent` text are kept, photos are not, so offline replay of old jobs is limited. `usage` has no latency column; `jobs.created` is the finish time (STATS note).
8. The gate chain is first-match: only the first failing gate is named; the others stay hidden unless they are the chem/calc/reading warnings (1009-1012). Measured gate false-alarm data exists only for the 22 drafts of DECISION-004 and the 294 answers of DECISION-005.
9. Ground truth is missing (STATS header): correctness is not measurable; proxies are 17 of 684 replies deleted (2.5%) and 11.2% repair rate.
10. Verify is shown the reply (condition A); DECISION-002/-003 measured A at 12/12 on final, statement and consistent errors, 9/12 on steps (3 misses were heading numbers). Blind verify exists only in tools/.
11. Log noise to filter when analysing: 1,578 "server closed" (10-15 only), 461 rate-limit (old fork), 83 send_file timeouts, 74 handwritten formula-as-text, 48 CHAT_WRITE_FORBIDDEN reactions, 30 unreadable (elevated) files (STATS section 7).
12. Test suite: 42 `tests/test_*.py` files (names only read; no run in this chunk).

## 6. Where a swap or a new gate plugs in

Model swap:
- `config.json` `models.triage|solve|verify` and `timeouts` -> `Service.process` lines 868, 876, 882, 898, 943; `confirm()` 1033. Config-only.
- Repair model is not separate: add `models.repair` and use it at lines 932 and 974 (currently `models["solve"]`, `timeouts["solve"]`).
- Transport-level changes (effort, budget, max-turns, fallback model, provider switch): `llm.run` (llm.py:36-90), `cmd` list at 46-57; usage fields mapped at 85-87; `Service.ask` (777) is the single place that records usage.
- Stage cache or retry policy: wrap `Service.ask` (777) or key `self.attempts` (150, 523).
- The product pipeline has its own copy: `product.solve_task` (product.py:48, inner `ask` at 57).
- Eval harness hooks: `tools/draft_eval.py:138 run_case`, `tools/verify_eval.py:294/302 condition_a/b` take `call=llm.run`, so a swapped model can be evaluated offline.

New gate:
- Post-solve deterministic gate (like chem/arith/bio): add a module with `check(message) -> list` and call it beside `chem.check`/`arith.check` at lines 955-957; add its name to `warnings` (963-968) if it should only warn, or add an `elif` before the 997-1006 block if it should draft. Warning wording lives in `disclosure.WARNINGS` / `with_warnings` (disclosure.py:44).
- Pre-send model gate: add a stage between verify (943-953) and the elif chain (986) via `ask(...)`; extra verifier fields go in `VERIFY_SCHEMA` (service.py:52) and `prompts/verify.md`.
- Pre-solve gate: between triage (884-892) and solve (898), using `triage` fields; schema `TRIAGE_SCHEMA` (29).
- Context/prompt changes: `chat_text` (737), `earlier_text` (864), context window at 825-848.
- Format gate: `lint.lint_reply` (lint.py:208) is called at 930, 941, 983 and product.py (solve_task).
- Delivery decision: reason string -> `draft()` (438) vs `send_answer()` (323); unrendered pages check at 337.
- Threshold: `rt.min_confidence` (control.Runtime, control.py:63) used at 999 and 1044.
- New solve output field: `SOLVE_SCHEMA` (41) + `prompts/solve.md` "Fields" section (line 139) + the trace (903).

Facts vs assumptions: line numbers were read from source; per-call averages are measured from `state.db`; prompt token sizes are chars/4 estimates unless labelled measured.
