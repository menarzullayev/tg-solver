# Chunk 3 - Orchestration and reliability: Repo A (oliy-matematika-tv) vs Repo B (tg-solver)

Status: read-only analysis, 2026-11-17. No source file was modified. No secret value was read or printed.
Notation: `A:` = `D:\Linux\Projects\oliy-matematika-tv\app\api\src\ai\` unless another path is given; `file:line`.
Labels: FACT (read in code / measured), INFERENCE (derived from code), UNKNOWN (not verifiable here).
B sample: `~/.tg-solver/state.db` (read-only aggregates) and `service.log` (+`.1`), window 2026-11-12 19:41 .. 2026-11-17 12:23 (log) and
2026-10-10 .. 2026-11-17 (jobs table). No message text was read.

---------------------------------------------------------------------------------------------------

## 1. A's job state machine

Model: `AiJob` row, `status` String default `queued` (prisma/schema.prisma:1082, comment says queued|running|done|failed; the code also uses
`awaiting`). Fields: `costUsd`, `error`, `meta` (JSON string), `createdAt`, `finishedAt`, `priority` (1=Pro, 0=free) (schema.prisma:1077-1094).
Config singleton `AiConfig`: `enabled=false`, `dailyFreeLimit=3`, `monthlyBudgetUsd=50`, `estCostUsd=0.25`, `budgetAlertMonth`, `provider="subscription"`
(schema.prisma:1064-1075).

States: `queued`, `running`, `awaiting` (user must pick one of several tasks on a photo), `done`, `failed` (terminal; `error` holds the reason).
"Failed" is both an error state and the REFUND mechanism: the daily counter only counts `queued|running|awaiting|done`
(ai-queue.service.ts:47, 62), so any `failed` job frees the user's attempt.

| # | Transition | Trigger / code | Guard (compare-and-set) | Notes |
|---|---|---|---|---|
| T0 | (none) -> `queued` | `enqueue()` inside one `$transaction` (ai-queue.service.ts:56-106) | quota + budget decision in the SAME tx as the insert (:76-89, :104) | `priority = pro ? 1 : 0` (:104). Bonus attempt consumed in the same tx (:99-103). Test: parallel enqueue never exceeds limit 3 (test/ai-queue.test.mjs:94). |
| T1 | `queued` -> `running` | `claim()` (ai-solve.service.ts:287-301) | `updateMany where {id, status:"queued"}`; wins only if `count===1` (:297-298) | Candidates: `orderBy priority desc, createdAt asc, take 20` (:288). Photo job whose image file is not yet on disk is skipped for < 2 min (`IMAGE_WAIT_MS`, :58, :296); after 2 min it is claimed and fails `image_missing` (:392). Test: two workers claim once (test/ai-solve.test.mjs:162), DEF-034 race (:173, :194). |
| T2 | `running` -> `done` | `queue.complete(jobId, cost, extra)` (ai-queue.service.ts:129-141; called ai-solve.service.ts:449) | none (plain `update`) | `costUsd = max(0, cost)`; meta enriched (provider, solution, final_answer, models...). |
| T3 | `running` -> `failed` (pipeline error) | `res.status==="error"` (:428-432) or thrown (:469-474) | none | `queue.fail(id, error.slice(0,300), cost)` (ai-queue.service.ts:144-146). User gets generic "bu safar yechim chiqmadi, urinish qaytarildi" (:89, :430); internal error text does NOT leak (test :151). |
| T4 | `running` -> `failed` (clarification / cannot solve) | status `need_clarification` / `cannot_solve` / `solution_is_correct` (:465-468) | none | Note sent first, then `fail(status, cost)`: attempt refunded but cost stays in budget (test :137). |
| T5 | `running` -> `awaiting` | scan finds >= 2 tasks (:396-416) | `updateMany where status in (queued,running)` so a user stop is not overwritten (:408-411) | Stores `scanCost` in `costUsd` and meta, keeps image (`keepImage`). Counted in daily quota while waiting. |
| T6 | `awaiting` -> `queued` | callback `ai:<id>:<idx|all>` (:651-676) | owner check (:653-654), `updateMany where status "awaiting"` (:673-674) | Double press = one effect. `meta.selection` appended to prompt (:418). |
| T7 | `awaiting` -> `failed` `cancelled` | callback `cancel` (:660-667) | `updateMany where status "awaiting"` | image unlinked on success of CAS. |
| T8 | `awaiting` -> `failed` `choice_timeout` | `expireAwaiting()` on every tick (:323, :735-748) | CAS `status:"awaiting"` | TTL 15 min (`CHOICE_TTL_MS`, :59); batch 20 per tick; image unlinked. Test :374. |
| T9 | `queued|running` -> `failed` `stopped_by_user` | `stopJob()` (ai-stop.ts:165-186) via button `stop:<uuid>` or Bot API 10.3 `stopped_message_generation` | `updateMany where {id, userId, status in (queued,running)}`; `count!==1` => `already_done` (:182-183) | Owner-only (:172); draft-id lookup only among the owner's active jobs (:175-177). Then `StopRegistry.request` SIGKILLs the child (:184, ai-stop.ts:69-77). Two simultaneous stops = exactly one wins (test/ai-stop.test.mjs:204). |
| T10 | `running` -> `failed` `restart_recovered` | `onModuleInit` (ai-solve.service.ts:197-200) | `where status="running"` | ONLY `running` (child died with the process). `queued` jobs survive restart and continue (:196 comment). |
| T11 | `queued|running` older than N -> `failed` `stuck_recovered` | `recoverStuck(15 min)` (ai-queue.service.ts:149-155) | `updateMany` | FACT: defined and unit-tested (test/ai-queue.test.mjs:103) but NEVER CALLED from production code (grep over `app/` excluding tests/worktrees/dist: only the definition). Documented as active in docs/qa/PLATFORM_ROADMAP_DECISIONS.md:35. See open questions. |
| T12 | `done` -> `done` (cost increment) | Batafsil expansion, recheck | CAS on exact `meta` string: `updateMany where {status:"done", meta: job.meta}` (:945) | Not a state change, a cost-accumulating side flow; `costUsd: {increment: cost}` (:975). |

Runtime bounds (not DB states):
- Worker loop: `setInterval(tick, 2000)` (:205); `tick` = expireAwaiting, cleanDocs, pro.expireDue, then `while running < maxConcurrent` claim+process (:322-334).
  `AI_MAX_CONCURRENT` default 2 (:147). Errors in tick are logged, never crash the loop (:205).
- Whole pipeline child process: SIGKILL after `PIPELINE_TIMEOUT_MS = 10 min` (:57, :576); router child 30 s (ai-intent-run.ts:19, :30).
- Per-job context (`AsyncLocalStorage jobContext`, ai-stop.ts:61) ties child kill and topic thread to the job; `process()` `finally` always clears the
  stop entry and removes the stop button (:343-347).
- After a stop, `guardHost` makes every outbound `send*/edit*` and `queue.complete/fail` a no-op for explain/create jobs (ai-stop.ts:126-145); solve path
  checks `stops.isStopped` after each await (:383, :399, :412, :426, :470).

Job kinds / intents: `image_solve`, `explain`, `create`, `router`, `daily`, `practice`... (ai-queue.service.ts:8). Router-cost rows are written directly as
`status:"failed", error:"router_cost"` so they are budget-only and never eat a user's quota (ai-solve.service.ts:509-513).

---------------------------------------------------------------------------------------------------

## 2. Retry / drop policy of A (error class -> action -> limits)

Key design choice (FACT): A has NO job-level retry of the model pipeline. A failed solve is closed (`failed`), the user attempt is refunded, the user
is told to resend. Retries exist only at the transport level and as degradation fallbacks.

| Error class | Where | Action | Limits |
|---|---|---|---|
| Pipeline returns `status:"error"` (model/CLI failure, bad JSON, rc!=0, kill) | ai-solve.service.ts:428-432, :586-594 | `fail(job, error, cost)`, generic apology, attempt refunded | no retry; `error` truncated to 300 chars (ai-queue.service.ts:145); stderr tail 800 chars, secrets masked (ai-solve.service.ts:573, `maskSecrets` ai-provider.ts:48-52) |
| Pipeline timeout | :576 | SIGKILL -> `close` -> no JSON -> `status:"error"` `pipeline rc=null ...` (:593) -> same as above | 10 min; cost of a killed run is not recorded (no result JSON) - INFERENCE |
| Provider credential missing | :558-562 | no spawn, returns `provider_key_missing:<provider>` error, counts as provider failure | no automatic fallback to the other provider (comment :556; ai-provider.ts:35-44) |
| Telegram network exception (`fetch failed`, keep-alive reset) | `fetchRetry` :117-130 | retry same request | `tries=3`, sleeps 300 ms, 600 ms; HTTP responses (incl. 4xx/5xx) are returned, NOT retried (test :206; DEF-035 in DEFECT_REGISTER.md:119) |
| Telegram thread/topic gone | :773-777, :531-535 | forget topic, resend into plain chat | once per call |
| Rich message rejects keyboard | :834-840 | resend without keyboard + tiny follow-up with button | 1 extra try; then HTML text fallback `sendMessage` with first 3900 chars (:841-845) |
| Button `style` rejected | `callWithStyleFallback` (ai-ui.ts:48-) | retry without style | 1 retry |
| `can_stop` rejected on draft | :823-828 | retry once without, never ask again (`canStopRejected`) | process-lifetime flag |
| Router (Haiku) failure | ai-intent-run.ts:26-37 | returns null -> deterministic heuristic | no retry, 30 s |
| Scan (cheap pre-pass) failure | ai-solve.service.ts:397 `.catch(()=>null)` | skip scan, solve directly (test :391) | no retry |
| Image download failure / too big | :268-274 | `fail("download_failed"/"image_too_big")`, apology, refund | transport 3x via fetchRetry first; size limit 10 MB checked before and after download (:759, :763) |
| Image missing at claim | :296, :392 | wait 2 min, then fail `image_missing` | 2 min |
| Choice not made | :735-748 | `choice_timeout`, refund, image removed | 15 min |
| User stop | ai-stop.ts:182 | `stopped_by_user`, child SIGKILL, refund, not counted as provider failure (:599-600) | idempotent |
| Process restart | :197-200 | `running` -> `restart_recovered` (refund), `queued` continue | only `running` |
| Explain/create failure | ai-intent-run.ts:230-233, :267-276, :277-286, :290-293 | fail+apology; unsafe/over-long/outside-dir file is deleted and NOT sent (`create_refused:<reason>`); `send_failed` | no retry; all refunded |
| Batafsil (expansion) failure | :957-982 | meta `bfState:"failed"`, cost still booked | `BF_MAX_TRIES_PER_JOB=2`, running-stale 12 min > 10 min pipeline cap, 10/user/day, 2 concurrent (ai-batafsil.ts:10-14) |
| Recheck run stuck | scripts/ai-recheck.mjs:19, :112, :126-128 | `running` older than 15 min can be re-claimed; per-row CAS | `STALE_RUNNING_MS = 15 min`; child timeout 5 min (:56) |
| Pro payment anomalies | ai-pro.ts:265, 301, 308 | admin alert, Pro NOT granted / manual | out of chunk scope |

What is dropped vs retried (summary): infrastructure hiccups at the Telegram transport are retried (3x, cheap); model-side failures are never retried,
they are refunded and surfaced. Rationale visible in code comments: model calls cost money and the user can resend (refund makes this free).

---------------------------------------------------------------------------------------------------

## 3. Budget, quota and guard (exact parameters)

### 3.1 Quota (ai-quota.ts, real file line numbers)
- Day/week/month boundaries are Tashkent time, UTC+5 without DST (`TZ_OFFSET_MS`, ai-quota.ts:4; `tashkentDayStart` :6-10; `tashkentMonthStart` :12-16;
  `tashkentWeekStart` Monday 00:00 :40-44).
- Per-intent daily limits (free): solve = `ai_config.daily_free_limit` (default 3), explain 5, create 1 (`DEFAULT_INTENT_LIMITS`, ai-quota.ts:27).
  Counted per job KIND, so intents never eat each other's quota (ai-queue.service.ts:62).
- Pro: solve 10 / explain 15 / create 2 per day + weekly solve cap 50 (`PRO_INTENT_LIMITS`, `PRO_WEEKLY_SOLVE_CAP`, ai-quota.ts:36-37). Pro daily limit =
  `max(Pro limit, free limit)` (:82). Pro price 400 Stars / 30 days (ai-pro.ts:24-27); Pro jobs get `priority 1` (ai-queue.service.ts:104).
- Bonus attempts (referral) are only used by free plan AFTER the daily limit is used (ai-queue.service.ts:72-75; ai-quota.ts:101) and are consumed in the same
  tx as the job insert (:99-103).
- Admins (`role admin|superadmin` or `ROOT_TELEGRAM_IDS`) skip daily limits but NOT the budget (ai-quota.ts: `isAdminUser`, `unlimited` handled after budget check :88-89).
- Garbage limit value => 0 (fail-closed) (`dailyLimitFor` :77-82).

### 3.2 Budget (fail-closed)
- Decision order in `decideQuota` (ai-quota.ts:84-104): (1) `!enabled` -> `disabled`; (2) budget; (3) unlimited; (4) Pro weekly cap; (5) daily remaining;
  (6) bonus; (7) paid credit (not wired); else `daily_limit`.
- Budget formula (ai-quota.ts:86-88): `reserved = inFlight * estCostUsd`; deny when `spentMonthUsd + reserved + estCostUsd > monthlyBudgetUsd`.
  Defaults: `monthlyBudgetUsd=50`, `estCostUsd=0.25`, `enabled=false` (schema.prisma:1066-1069). `inFlight` = global count of `queued|running` (ai-queue.service.ts:63).
- `spentMonthUsd` = `SUM(costUsd)` over jobs with `status in (done, failed)` created since Tashkent month start (:64). So: failed jobs keep their cost
  (money was spent), refunded for the user but not for the budget (test/ai-queue.test.mjs:58). `awaiting` jobs' scan cost is not summed until the job is
  finalised (INFERENCE from :64 filter; small leak).
- Cost per job: real `cost_usd` returned by the Python pipeline (`total_cost_usd`-like), plus scan cost (`extraCost`, ai-solve.service.ts:394-398, :427) -> `complete(cost)`.
  Router cost recorded as separate `kind:"router"` rows (:509-513). Batafsil adds to original job (`increment`, :975). Recheck adds to original job (ai-recheck.mjs:150).
- `extraAllowed()` (ai-queue.service.ts:114-122): the "Batafsil" button checks only enabled + budget (no quota).
- Admin tool `scripts/ai-config.mjs`: `show|enable|disable|set <key> <value>|set provider ...`; bounds: dailyFreeLimit int 0..1000, monthlyBudgetUsd 0..100000,
  estCostUsd 0.01..100 (ai-config.mjs:9-13). Provider switch requires the credential NAME to exist in the server env file (:34).
  Inconsistency (FACT): `show` sums ALL statuses (:49) while the queue sums `done|failed` only (ai-queue.service.ts:64); `ai-recheck.mjs` budget guard also sums all statuses
  and compares `spent >= budget` without the in-flight reserve (ai-recheck.mjs:121-122). DEF-036 (show showed $0) was fixed (DEFECT_REGISTER.md:119).
- Documented measured economics: warm text solve about $0.04 vs cold about $0.10 (docs/qa/AI_DECISIONS_2026-11-14.md:24); live tests text $0.0395, image $0.0496
  (docs/qa/PLATFORM_ROADMAP_DECISIONS.md:55); scan about $0.009 (docs/qa/CURRENT_STATE.md:10).

### 3.3 Abuse guard (ai-guard.ts; pure in-memory, resets on restart; header ai-guard.ts:1-6)
`DEFAULT_GUARD` (ai-guard.ts:20-28): `perMinute 6`, `windowMs 60 000`, `maxImageBytes 10 MB`, `pauseMs 10 min`, `strikesToPause 2`, `strikeTtlMs 10 min`,
`quietMs 5 000`. Env overrides `AI_RATE_PER_MIN`, `AI_PAUSE_MIN`, `AI_MAX_IMAGE_MB` (invalid ignored; :59-70). Options validated as positive ints (:49-56).
`check()` (:89-125) order: paused (silent) -> sliding window of accepted stamps -> on excess: if inside `quietMs` silent, else strike (reset after `strikeTtlMs`),
second strike => pause 10 min -> `too_big` -> `busy` (>= 1 active DB job of the user) -> accept. Notices to the same user are rate-limited by `quietMs` to prevent
reply floods. Idle users pruned every 60 s (:137-145). 7 unit tests incl. negative cases (test/ai-guard.test.mjs:8-65).
Guard sits in `runPreflight` BEFORE any model call or quota (ai-solve.service.ts:227-232): blocked message never reaches the model.

### 3.4 Provider switch (ai-provider.ts, ai-config.service.ts)
- Providers: `subscription` (env `CLAUDE_CODE_OAUTH_TOKEN`) default, `api` (`ANTHROPIC_API_KEY`) (ai-provider.ts:6-13; schema default).
- Read from DB on EVERY call (no deploy): `execPython` reads `queue.config().provider` (ai-solve.service.ts:557). Unknown value -> `subscription` (ai-provider.ts:24-26).
- Only the chosen credential reaches the child env; the other (and `ANTHROPIC_AUTH_TOKEN`) is stripped because the CLI prefers an API key when both exist and would silently
  bill the wrong account (ai-provider.ts:35-44, comment :29-33; spawn env built at ai-solve.service.ts:566).
- Missing credential for the chosen provider = no spawn, error `provider_key_missing:<p>` (ai-provider.ts:38; test/ai-provider.test.mjs:122).
- NO automatic fallback (explicit decision, comments ai-solve.service.ts:144, :556; test :122 "avtomatik almashmaydi"). Admin switches via HTTP `PATCH admin/ai/provider`
  (roles admin|superadmin; 400 invalid, 409 key missing; ai-config.service.ts:31-37, 59-70) or `node scripts/ai-config.mjs set provider <p>`.
- Secrets masked in every captured error (`maskSecrets`, values > 8 chars, ai-provider.ts:48-52; used ai-solve.service.ts:567, :583, :593).

---------------------------------------------------------------------------------------------------

## 4. Alerting and health design in A

| Signal | Trigger | Dedupe | Recovery notice | Code |
|---|---|---|---|---|
| Monthly budget exhausted | enqueue denied with reason `budget` | once per Tashkent month, persisted: `ai_config.budgetAlertMonth` compared to `YYYY-MM` and updated INSIDE the enqueue tx (race-safe); alert sent after commit | none (INFERENCE: if admin raises the budget and it is exhausted again the same month, no second alert) | ai-queue.service.ts:90-96, 107-109 |
| Provider failing | `ProviderHealth.record()` returns true exactly when the consecutive-failure counter `=== 3` (per provider) | once per streak (counter keeps growing so `===` never fires again); in-memory, lost on restart; reset on first success | none | ai-provider.ts:17, 54-70; ai-solve.service.ts:600-611. Message tells admin the exact command to switch provider. Counted as failure: `status==="error"` of ANY `execPython` call incl. router/scan/warm, missing credential (:560). Not counted: user stop (:599-600); `cannot_solve` etc. count as success. |
| Daily channel post problems | skipped / failed / send / uncertain | "once per streak" comment | - | ai-daily.service.ts:157, 259, 344, 350, 358-364 (outside this chunk, pointer only) |
| Pro payment anomalies | no charge id / write error / validation failed / new sub / refund | none | - | ai-pro.ts:265, 301, 308, 313, 350 |
| Transport | `alertAdmins`: loops `ROOT_TELEGRAM_IDS`, `sendMessage`, 10 s timeout, failure only logged (`ai_alert_failed`); no retry, no queue | none at transport level | - | ai-queue.service.ts:157-173 |
| Site down (external watcher, PC) | `ops/watch.mjs`: scheduled task every 3 min, checks `web=200` and `api in {401,200}` (watch.mjs:19-22) | state machine `decide()` (watch.mjs:38-65), state persisted in `ops/data/watch-state.json` | YES: `recovered` alert with minutes down (:43, :110-115) | see below |
| Backups | `ops/server/backup.mjs` daily on server; `ops/pull-backup.mjs` daily 04:30 pulls to PC and restore-drills | n/a | n/a | below |

`ops/watch.mjs` policy (`POLICY`, watch.mjs:24): `failsBeforeEnsure 2` (2 consecutive failures = about 6 min), `ensureCooldownMs 10 min`, `maxEnsurePerHour 3`, `realertMs 30 min`.
Actions: on 2nd consecutive failure -> call the server `_sup_boot.php?action=ensure` (idempotent supervisor restart) and send `down` alert ONCE (`alertedDown`);
when 3 ensures/hour are used -> `giveup` alert every >= 30 min; on first healthy check after alert -> one `recovered`. A control probe to `api.telegram.org`
prevents false "down" when the PC itself is offline (`pc_offline_skip`, watch.mjs:78-82). All output masks `BOT_TOKEN`/`SUP_BOOT_TOKEN` (:35, :87). 10 tests, mutation-checked
(DEFECT_REGISTER.md:112). Known limits (ops/README.md:20-23): monitoring stops if the PC is off; each admin id must have pressed `/start` on the bot (R2,
DEFECT_REGISTER.md:113: one id got HTTP 200, one HTTP 400).
Backups: `ops/server/backup.mjs` uses `VACUUM INTO`, `integrity_check`, mode 600, keeps `keepDaily=14` + `keepWeekly=8` (backup.mjs:30-48); `pull-backup.mjs` copies the newest file via
scp, opens it read-only, `integrity_check` + counts users/questions (restore drill), keeps 30 (pull-backup.mjs:25-39). Measured: `pull_ok users=1 questions=35 restore_drill=ok`
(DEFECT_REGISTER.md:115).
Cache warm-up (cost reliability, not availability): `warmTick` every 5 min (`WARM_CHECK_MS`, ai-solve.service.ts:61, 202-204); warms only if `enabled`, no running job and
`now - max(last job createdAt, finishedAt, lastWarmAt) >= 50 min` (`WARM_IDLE_MS`, :60, :101-103, :304-316); runs `aisolver.product --warm`; result only logged
(`ai_warm`, cache_read/cache_create per call). FACT: warm cost is NOT written to `ai_jobs`, therefore NOT counted in the monthly budget (comment :303 "faqat logga yoziladi").
Disable with `AI_WARM_ENABLED=0` (:202). Rationale comments: Anthropic cache lives 1 h, cold job about 2.5x dearer (:60, :303). Test: test/ai-solve.test.mjs:439-447.

---------------------------------------------------------------------------------------------------

## 5. Side-by-side with B and B's gaps

### 5.1 What B does today (FACT, files read: tgsolver/service.py, store.py, lifecycle.py, control.py, housekeeping.py, llm.py, config.json)
- Single-threaded loop: `main()` -> `svc.cycle()` -> `pruner.tick()` -> `life.heartbeat()`; sleeps `poll_seconds` (15) only after a failure or without events (service.py:1136-1170).
  One batch at a time: a Claude call is a blocking `subprocess.run` with timeout (llm.py:63-68); config timeouts triage 180 s, solve 900 s, verify 600 s (config.json).
- "Job" = a group of `messages` rows with `status='new'` per (chat, sender) quiet for `settle_seconds=30` (store.py:84-92). Terminal state is a row in `jobs` (`outcome`) and
  `messages.status='done'` via `Store.finish` (store.py:267-273). Outcomes seen in the live DB (5890 jobs since 2026-10-10): ignored 5059, replied 471, stale 123,
  skipped_answered 40, draft_need_clarification 40, draft 40, checked_ok 39, asked 26, draft_cannot_solve 23, failed 22, deleted 6, confirmed 1.
- Retry: ANY exception in a batch (not only infrastructure) increments an IN-MEMORY dict `self.attempts[(chat, last_msg_id)]` (service.py:523); at `max_attempts=3` the batch is
  finished as outcome `failed`, the reaction is cleared, and `report_failure` posts a notice to `drafts_chat` (service.py:529-534, 695-703). No backoff: the batch is retried on the
  next cycle (event-driven wait or 15 s). `McpError` also closes the MCP client (:527-528).
- Age gate: `max_age_minutes=180` at the START of `process` -> outcome `stale` (service.py:808-809); skipped when forced by owner command. 123 stale outcomes in the sample.
- Dedup against owner: `skipped_answered` when the owner's account already replied (service.py:810-811).
- Throttles: `max_questions_per_hour=3` per chat for clarification questions (config.json; service.py:920); `send_gap_seconds` per chat (service.py:283-292); `block`/`pause` commands
  (control.py:186-201, 118-125); `FloodGate` handled implicitly by event-driven `watch.py` (watch.py:4).
- Cost: recorded per call in table `usage` (`stage, model, tokens, cost`) (store.py:53-57; `Service.ask` service.py:777-784), reporting via `--usage DAYS` (service.py:1121-1128). No budget check anywhere
  (grep for budget/quota in tgsolver: no hits). Measured in the live DB since 2026-11-05: 6538 calls, $126.93 total (solve/opus 544 calls $76.00, verify/opus 431 $37.84, repair/opus 61 $7.63,
  triage/haiku 4559 $2.97, exp_verify/sonnet 48 $1.92, triage_text/haiku 895 $0.57).
- Health: `Lifecycle` writes `run.json` (pid, start, alive every 60 s) and explains the previous run's end at next start (stopped by stop.ps1 / ended with the computer / crashed) (lifecycle.py:65-99,
  121-133); `single_instance` lock (service.py:1101-1111); `crash.log` via faulthandler (lifecycle.py:149-155). `housekeeping.Pruner` deletes pages/media older than 24 h hourly (housekeeping.py:189-229).
- Alerts: only `report_failure` for a dropped batch (service.py:695-703) and per-command replies. No provider health, no external watcher, no dedupe.
- Log sample (service.log + .1, 2026-11-12..11-17): 574 WARNING, 3 ERROR; 366 `telegram connection` warnings, 359 of them `Rate limit exceeded (FloodGate)` from `list_messages`;
  9 `haiku: timeout after Ns`; `attempt N` failure classes: downloaded file not readable by this service (about 30), send_rich_message Telegram errors (6), pages not sent GEN-ERR (about 6),
  haiku timeout (9), WinError "filename or extension is too long" (3 in the jobs table; fixed 2026-11-09 per llm.py comment), MCP tool timeout (1). 3 starts in the window; lifecycle logged 3 "previous run" lines.

### 5.2 Gaps per item (B vs A)

| Item | A | B | B's gap |
|---|---|---|---|
| State machine | explicit DB statuses `queued/running/awaiting/done/failed` with CAS on every transition | `messages.status` (`new/me/cmd/done`), `jobs.outcome` written only at the end; no persisted `running`; no `claim` | no persisted in-flight state, so no recovery semantic and no visibility of what is being processed; fine while single-threaded. Crash mid-batch leaves rows `new` -> reprocessed (acceptable, but attempts counter is reset - see next row). |
| Retry counter | none (no retry); transport 3x only | 3 attempts per batch for ANY exception, counter in memory only (service.py:150, 523) | counter lost on restart (a poison batch can crash the process in a loop and never reach 3); no exponential backoff; no classification: a deterministic error (unreadable file, WinError) burns 3 expensive attempts the same as a transient one; a provider outage can drop 3 requests in 3 cycles in minutes (Pro-limit exhaustion would drop requests, not pause). |
| Drop policy / user-visible refund | failed = refund + apology, user can resend | dropped batch -> `failed` outcome + notice to drafts chat (owner only); the group member gets nothing | no distinction between "dropped because of infra" vs "not a task"; request is lost for good (message already `done`). A `retryable` flag + later replay is missing (`--replay` exists manually, service.py:1061-1072). |
| Stuck / timeout | child SIGKILL 10 min; restart recovers `running`; `expireAwaiting` 15 min; (`recoverStuck` defined, not wired) | per-call subprocess timeout only (triage 180, solve 900, verify 600); whole batch can legally take 180+900+600+... sequentially and blocks every other chat and owner commands | head-of-line blocking; no per-batch wall-clock cap; no watchdog if the loop itself hangs (heartbeat `alive` is written from the same loop, so it stops - detectable but nobody checks run.json). |
| Budget accounting | per-job `costUsd` in DB, monthly sum, reserve for in-flight, fail-closed, admin alert once/month | per-call `usage` rows and `--usage` report, no limit, no alert | no budget cap at all: a loop or a busy group can burn Opus money unnoticed ($126.93 in 12 days; solve+verify opus = 90%). No cost per request (it is per call, joinable by `chat,msg_id` but not summarised). |
| Rate limit / guard | per user: 6/min, 1 active job, 10 min pause after 2 strikes, 10 MB image | per chat clarification cap 3/h (`max_questions_per_hour`), `send_gap_seconds` per chat, `block` list, `settle_seconds` batching | no per-sender request rate cap or active-job cap; a flood from one sender in a watched group costs triage (haiku, cheap) and possibly solve calls; `is_small_talk` and bot-sender filters are heuristics, not limits. Nothing limits Opus calls per hour/day. |
| Provider failure handling | provider switch (subscription vs api), strips other credential, alert at 3 consecutive failures per provider, no auto switch | one path: `claude -p` with the machine's login (llm.py:44-69); errors become `LLMError` -> batch attempt | no provider health streak, no admin alert, no way to switch to an API key; rate-limit of the subscription is indistinguishable from other errors. |
| Cache warm-up | idle 50 min -> warm call, every 5 min check | none | measured on B below: 64 of 544 Opus solve calls had `cache_read=0` (cold) at $0.1946 avg vs $0.1324 for 480 warm calls; upper bound of savings about 64 * $0.0622 = about $4 of $76 (about 5%). Triage (haiku) has 4523/4559 calls with cache_read>0 already. |
| Stop / cancel / refund | user can stop; job refunded; child killed; idempotent | owner commands `.pause/.resume`, `.undo`; nothing cancels a running batch | `.pause` only affects NEW batches (cycle checks `rt.paused` before collecting batches, service.py:512-513); no way to abort a running 900 s solve. (Refund is not applicable to B: no per-user quota.) |
| Admin alerts / dedupe | once-per-month (DB), once-per-streak (memory), watcher state machine with cooldowns and recovery notice | one message per dropped batch to `drafts_chat`; no dedupe, no recovery notice; if `send` to drafts chat fails it is only logged (service.py:701-703) | a systemic failure (e.g. FloodGate or login expiry) produces N identical notices; nothing tells the owner the service is healthy again; nothing alerts on provider/MCP outage as such (366 FloodGate warnings were visible only in the log). |
| External health watcher | `ops/watch.mjs` (separate process, 3-min cadence, auto-heal, control probe) | `Lifecycle` only explains the previous death at next start | no one watches `run.json.alive`; if the process or PC dies silently, the owner learns only when answers stop. |
| Backups | daily VACUUM INTO + off-server pull + restore drill | none for `state.db` found in the read files (UNKNOWN: a backup may exist elsewhere; a `backup-cutover-20261115-191227` folder exists in `~/.tg-solver`) | `state.db` (9.3 MB) holds `sent` rows needed for `.fix/.undo/.send` and the `jobs`/`usage` history. |
| Housekeeping | docs TTL clean hourly | pages/media TTL 24 h hourly | parity (B is fine). |
| Config-driven switches | DB `ai_config` + admin script/HTTP with bounds | `runtime.json` via owner commands, `config.json` | parity for runtime settings; no bounds table for `max_attempts` etc. |

---------------------------------------------------------------------------------------------------

## 6. Portability per mechanism

Legend: TRANSFER-AS-IS (logic can be copied, language port only), ADAPT (idea valid, needs redesign for B's architecture), NOT APPLICABLE.
Effort in engineer-hours is my INFERENCE from the amount of code and B's existing structure (single-process Python, SQLite, MCP client); no measured effect in A unless stated.
B is a single-user personal service (userbot account), A is a multi-user public bot: this decides most "NOT APPLICABLE" rows.

| # | Mechanism (A source) | Verdict | Why / adaptation | Risk | Effort | Measured effect |
|---|---|---|---|---|---|---|
| 1 | Provider health streak + one alert per streak (ai-provider.ts:54-70) | TRANSFER-AS-IS (as a 15-line class) | Count consecutive `LLMError`s in `Service.ask`; alert owner via the existing `send` to `drafts_chat`. Persist the counter or keep memory; add a recovery message (A lacks one). | low | 1-2 h | none in A (no incident data); B log shows 9 haiku timeouts + 21+ unreadable-file failures that would have produced alerts |
| 2 | Error classification retry vs drop (A: never retry model; transport retry only) | ADAPT | B retries ANY exception 3x. Split: transient (LLMError timeout/no result, McpError, FloodGate) -> retry with backoff/delay, persisted attempts; deterministic (file unreadable, WinError, bad input) -> drop immediately and notify. Keep A's principle "do not re-run expensive model calls blindly". | medium (changes behaviour on every failure) | 3-5 h + tests | B data: 22 `failed` jobs of 5890 (0.4%); most failure classes were deterministic (download not readable) and consumed 3 attempts each |
| 3 | Persisted attempts (A: status in DB) | ADAPT | Store `attempts`/`next_try` in SQLite (new column or small table) instead of `self.attempts` dict so restarts do not reset the counter. | low | 1-2 h | none |
| 4 | Monthly budget with in-flight reserve, fail-closed, `enabled` kill-switch (ai-queue.service.ts:60-97; ai-quota.ts:84-104) | ADAPT | Take the formula; spent = `SUM(usage.cost)` since month start (B already has the table, store.py:19-21); estimated cost per request from `usage_report` averages; when exceeded -> degrade (draft-only, or pause) and alert once per month. A's `estCostUsd` constant should become a measured per-stage average. `rt.paused` already exists as a kill switch. | medium: wrong threshold silently stops answers to students | 3-4 h | A: tests only (no measured savings). B data: $126.93 in 12 days; opus solve+verify+repair = about 96% of spend |
| 5 | Per-user rate guard (ai-guard.ts) | ADAPT (partial) | 1 active job per user is moot (single worker). Useful part: per-sender sliding window + strike/pause for floods in groups, in the pre-triage step. Notices must NOT be posted into groups (B is silent by design) - use `blocked` mechanism automatically + owner notice. | medium (false positives on legitimate burst of photos; B already batches by `settle_seconds`) | 3 h | none |
| 6 | Daily/weekly quota, Pro plan, bonus attempts, referral, Stars payments | NOT APPLICABLE | B has no end users with quotas; owner-only service. | - | - | - |
| 7 | Provider switch subscription/api key with stripped credentials (ai-provider.ts:35-44) | ADAPT | Only valuable as a fallback when the `claude` login hits its limit; needs a secrets file for the API key (user decision, cost impact). Must keep A's rule: never both credentials in child env. B's child env is currently inherited from the machine login. | medium (money + secrets handling) | 3-4 h | none |
| 8 | Stop button / cancel + refund (ai-stop.ts) | NOT APPLICABLE as is; ADAPT a small part | Refund is meaningless. A `.cancel` owner command that SIGKILLs the current `claude` child would address B's blocking 900 s calls; would require `subprocess.Popen` instead of `run` and a registry like `StopRegistry` (ai-stop.ts:64-104). | medium | 3-4 h | none |
| 9 | Claim with CAS / concurrency (ai-solve.service.ts:287-301, `maxConcurrent`) | NOT APPLICABLE now | B is single-threaded with a process lock. Becomes relevant only if B parallelises (would also reduce head-of-line blocking). | - | - | - |
| 10 | `recoverStuck` / `restart_recovered` | ADAPT | B needs "in-flight marker" in DB first; then at start reset markers older than N min (like ai-solve.service.ts:197-200). A itself never calls `recoverStuck` (fact) - do NOT copy that omission. | low | 2 h | none |
| 11 | Pipeline wall-clock cap + child SIGKILL (10 min) | ADAPT | B has per-call timeouts but no per-batch cap; add a total batch deadline (sum of stages) so a chat cannot block the loop for > N minutes. | low | 1-2 h | none |
| 12 | Cache warm-up (ai-solve.service.ts:101-103, 304-316) | ADAPT / OPTIONAL | Add a periodic call with the same system prompt for the Opus solve stage when idle > 50 min. Upper-bound saving about $4 per 12 days (about 5% of solve cost) by B's own `usage` data - marginal; note A does not book warm cost into the budget (fix when copying). | low | 2 h | A: "cold about 2.5x dearer", $0.10 vs $0.04 (AI_DECISIONS_2026-11-14.md:24). B: cold solve $0.1946 vs warm $0.1324 (1.47x) over 64/480 calls |
| 13 | Admin alert de-dup per month (DB flag) and per streak | TRANSFER-AS-IS (pattern) | Reuse for B's `report_failure`: aggregate identical failure classes per hour; send one "recovered" notice. Use a persisted key in `runtime.json`/SQLite. | low | 1-2 h | none in A; B: 359 FloodGate warnings in 5 days were silent |
| 14 | External watcher `ops/watch.mjs` (decide() state machine, control probe, cooldowns, recovery notice) | ADAPT | Watch B via `run.json.alive` age (lifecycle.py:121-133) and `service.log` mtime instead of HTTP probes; reuse `decide()` and `POLICY` shape (fails>=2, cooldown 10 min, 3/hour, realert 30 min); action "ensure" = restart the Windows task (needs owner approval: shared workstation, WorkBuddy rules). Alert path must not depend on the MCP that may be down (A uses Bot API directly; B has no bot token - UNKNOWN) | medium (auto-restart on a personal PC) | 4-6 h | A: health checks pass in production; no downtime statistics found. DEF-033 (site 530) was the trigger |
| 15 | Backups: `VACUUM INTO` + integrity + retention + off-machine pull + restore drill (ops/server/backup.mjs, pull-backup.mjs) | TRANSFER-AS-IS (the VACUUM/rotate/integrity part) | `state.db` is SQLite too; script is generic (`backup.mjs <db> <dir> keepDaily keepWeekly`). Off-machine pull needs a destination decision. | low | 1-2 h | A: `pull_ok ... restore_drill=ok` (DEFECT_REGISTER.md:115) |
| 16 | `fetchRetry` for transport (3 tries, 300 ms steps, retry only network exceptions) (ai-solve.service.ts:117-130) | ADAPT | B talks through MCP, not HTTP; its `McpClient`/`post` already close and reconnect; the equivalent is a bounded retry on `McpError` for idempotent reads (not sends: B comments that a failed send may have been delivered, service.py:285). | medium (duplicate posts) | 2 h | A: DEF-035 fix verified by tests only |
| 17 | Fallback ladders (rich -> no keyboard -> plain HTML) | ADAPT | B has analogous handwrite/pages fallbacks; no change needed beyond parity review. | low | - | - |
| 18 | Router cost accounted as separate budget rows | ADAPT | With #4: B's triage cost already in `usage`; nothing extra. | - | - | - |

Suggested order of value for B (INFERENCE): #2+#3 (persisted, classified retries), #13 (aggregate/dedupe alerts + recovery), #1 (provider/MCP health alert), #4 (budget kill-switch),
#14 (external watcher), #15 (backup), then optional #12.

---------------------------------------------------------------------------------------------------

## 7. Open questions

1. `recoverStuck` is documented as part of the behaviour (PLATFORM_ROADMAP_DECISIONS.md:35) but is not called by any production code. Is there a cron/admin call outside `app/` (e.g. server scripts)? If not, queued jobs that stay `queued` (for example if the API keeps running but the worker timer dies) would never be recovered; only `running` jobs are recovered, and only at restart. Verify on the live server before copying the idea.
2. Does `AI_MAX_CONCURRENT=2` plus `maxConcurrent` default hold in production env (`.env` not read, by rule)? Effective concurrency not verified.
3. Warm-up cost is excluded from the monthly budget (ai-solve.service.ts:303-316). Intended? Measured warm cost per call is only in logs (`ai_warm`), not available to me.
4. Stopped and timed-out jobs record cost 0 (killed before JSON result). How large is that under-count in production? No data in the files read.
5. `ai-config.mjs show` and `ai-recheck.mjs` sum all job statuses while the quota sums `done|failed` (inconsistency, section 3.2). Which is the intended definition of "spent"?
6. Budget alert is once per calendar month; after an admin raises the budget mid-month and it is exhausted again, no new alert is sent (INFERENCE). Intended?
7. For B: is a budget cap acceptable for an owner service (it would pause answers to students), or should the response be "degrade to drafts" and alert? Needs the owner's decision.
8. For B: which channel may the watcher alert through if the Telegram MCP itself is the failure (A uses a Bot API token directly; B config shows no bot token)? Is a second bot acceptable?
9. For B: is there any existing backup of `~/.tg-solver/state.db` (the `backup-cutover-20261115-191227` folder suggests a one-off)? Not verified.
10. B retries use an in-memory dict; was the "poison batch crashes the process" scenario ever observed? Log shows 3 starts in the window with "previous run" lines (lifecycle), but I did not correlate them with specific batches.

---------------------------------------------------------------------------------------------------

## Appendix: files read

A: src/ai/{ai-queue.service,ai-quota,ai-guard,ai-provider,ai-config.service,ai-solve.service,ai-intent-run,ai-stop}.ts, ai-pro.ts (plan/expireDue/refund parts), ai-batafsil.ts (constants),
ai-ui.ts (style fallback), prisma/schema.prisma (AiConfig, AiJob), scripts/{ai-config,ai-recheck}.mjs, test names of ai-{queue,quota,guard,provider,solve,stop,config-script}.test.mjs,
docs/qa/{DEFECT_REGISTER,CURRENT_STATE,PLATFORM_ROADMAP_DECISIONS,AI_DECISIONS_2026-11-14}.md, ops/{README.md,watch.mjs,pull-backup.mjs,server/backup.mjs}.
Not read: ops/watch.test.mjs, ops/server/backup.test.mjs bodies, ai-daily.service.ts (pointer only), env/secret files.
B: tgsolver/{service,store,lifecycle,control,housekeeping,llm,stats(head)}.py, config.json (no secrets present in file: ids and chat names only), tests grep for max_attempts,
`~/.tg-solver/state.db` aggregates (jobs outcome counts, usage cost/tokens), `service.log` aggregates (level counts, failure-class counts).
