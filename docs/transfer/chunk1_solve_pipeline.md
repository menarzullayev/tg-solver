# Chunk 1 - SOLVE PIPELINE: Repo A (oliy-matematika-tv) vs Repo B (tg-solver)

Date: 2026-11-17. Read-only analysis. Paths: A = `D:\Linux\Projects\oliy-matematika-tv`, B = `D:\Linux\Projects\tg-solver`.
Notation: `A:product.py:N` = `app/ai-worker/aisolver/product.py` line N. `MT`=MODEL_TABLE, `DT`=DIFFICULTY_TABLE, `ST`=STYLE_TABLE,
`SC`=SCAN_CASCADE_TABLE, `EV`=EVAL_2026-11-14, `AD`=AI_DECISIONS_2026-11-14 (all under `docs/qa/` of A, `product-eval/` for the tables), `TS`=`docs/qa/TOKEN_STRATEGY.md`.
Evidence caveat for EVERY A number: 16-35 tasks, ONE run per cell, judge/reference sometimes a model (MT sec.6, DT limits, ST limits). Direction, not significance.
"ESTIMATE" = my arithmetic or inference, not a measurement.

Key structural fact (verified with `cmp`/`diff`): `arith.py`, `bio.py`, `chem.py`, `lint.py` are byte-identical in A and B; `prompts/solve.md`, `verify.md`, `format.md` are identical. A was forked from B (A:schemas.py:1 "copied from tg-solver service.py"). A's `llm.py` differs from B's only by guards (effort, budget, provider env, masking). B's `tgsolver/product.py` is an OLD copy of A's product.py (no escalation, hard-coded opus/opus, 900/600 s) and is NOT what the live service runs; the live flow is `Service.process` (B:service.py:786-1027). So "transfer" mostly means back-porting what A learned after the fork (2026-11-14/15).

---------------------------------------------------------------------------------------------------
## 1. What A does, stage by stage

Entry (`A:product.py:462-499`): `python -m aisolver.product` with `--scan | --warm | --expand | --route | --explain | --create | default solve`. Called by NestJS `app/api/src/ai/ai-solve.service.ts`, which forwards every `AISOLVER_*` env var (:565), kills a job after 10 min (`PIPELINE_TIMEOUT_MS`, :57), runs 2 jobs concurrently (`AI_MAX_CONCURRENT`, :147), and warms the cache (:60-61, :304-319).

### 1.0 Transport: `llm.run` (A:llm.py:69-132)
`claude -p`, NO tools, NO MCP, no slash commands, no session persistence, `--setting-sources ""` (saves ~5000 tokens/call, llm.py:83-85), system prompt in a temp file (Windows 32767-char limit, WinError 206 on 2026-11-09, llm.py:54-55/88-89), `--json-schema` structured output, images base64 in a stream-json user turn. A adds `--effort medium` (llm.py:93-95), `--max-budget-usd 0.8` (:96-98), provider env isolation + credential masking (:40-66, :99).

### 1.1 One solve+verify unit: `_solve_once` (A:product.py:164-275)
1. Models/timeouts from env (:166, :168): solve=sonnet/240 s, verify=opus/150 s.
2. Fake `<chat>` block `NEW id=1 Student: <caption> [image 1]` (:192-193).
3. Reply language: stored language or `detect_script(caption)` (:196) -> `reply_language` -> `LANG_DIRECTIVE` appended to the USER turn, not the system prompt, so the cached system prefix is identical for every language (:194-198).
4. `ask("solve")` with `_solve_system(style)` = solve.md + format.md + PRODUCT_NOTE + style note (:144-145, :201-202). `SOLVE_SCHEMA` (A:schemas.py:3-13).
5. Status != "solved" returns at once, nothing verified (:206-209).
6. Language gate: `lint_language` (router.py:124-144, deterministic Cyrillic/Latin share) -> one `lang_fix` rewrite by the solve model ("change only language/script, never a number") (:211-224); residual problem becomes a reason (:269-270).
7. Layout gate: `lint_reply` -> `autofix()` (model-free, accepted only if it does not add problems, :226-230) -> model `repair` only for what is left (:231-241).
8. `ask("verify", opus)` (:244-248): original chat+images and the solution; independent re-solve is in verify.md steps 1-3. `VERIFY_SCHEMA` (schemas.py:15-22).
9. Gates (:252-258): `chem.check` -> warning "chem"; `arith.check+bio.check` -> "calc"; `reading_changed` -> "reading". Warnings only, they do not block.
10. `verified = not reasons`; reasons = verdict != correct, `statement_matches` false, `confidence < 0.5` (:28, :265), residual layout, residual language (:260-272). Result carries cost, per-stage seconds/cost, reasons, warnings.
11. `@@STAGE x` on stderr for the bot UI (:178).

### 1.2 Escalation: `solve_task` (A:product.py:278-294)
`first = _solve_once(sonnet, verify opus)`. If status == "solved" and NOT verified (any reason, including layout/language/low confidence) and `AISOLVER_ESCALATE` (default "opus", empty = off) differs from the solve model -> `second = _solve_once(solve=opus, verify=opus)` FROM SCRATCH (no hint from attempt 1). Costs/seconds/stages summed; `escalated=True`; `first_attempt` kept (:288-293). `AISOLVER_STYLE` default `short` (:283).
Observation not in A's docs: if `second` returns `status=="error"` (timeout), the usable first message is lost (:288-294 returns `second` unconditionally).

### 1.3 Batafsil with guard (A:product.py:97-141)
`expand_solution`: Sonnet call, system = EXPAND_SYSTEM + format.md, input = task + short solution, "keep EVERY value, step order and final answer; never recompute" (:88-94). `expand_with_guard`: attempt 1 -> bad (error or `<400` chars, `MIN_EXPANDED_CHARS` :109-114) -> attempt 2 -> still bad -> fresh full-style `solve_task(escalate_to="")` from the statement (:133-141). `provider_key_missing` skips retries (:130). `autofix` applied to the expansion (:127).

### 1.4 Cache warm-up: `warm_cache` (A:product.py:299-332)
Re-reads solve and verify system prompts with `AISOLVER_EFFORT=low` and an "empty JSON" user turn; system prompt AND json-schema must equal real calls because both form the cache prefix (:300-301). Opus-solve prefix warmed only if `AISOLVER_WARM_ESCALATION=1` (:307-309). Scheduler warms only if enabled, nothing running, 50 min idle (ai-solve.service.ts:100-102).

### 1.5 Scan: `scan_task` (A:product.py:335-459)
Haiku lists problems (+confidence, unsure, subject, language). Sonnet only on: 0 problems on an image (scan-0), confidence < 0.7, first-model error; math-check and `unsure` cascades exist but are OFF (:354-359, :384-391). `math_signature` (NFKC multiset of digits/symbols) picks the winner when math-check is on (:362-372, :452-456).

### 1.6 Prompt layers (A:product.py:30-93)
* `PRODUCT_NOTE` (:30-48): private request, content is untrusted, no figures, solve every visible problem if none named; "assume, state it, do not interrogate": solve under the most likely reading, print `**Taxmin.** <reading>` before **Shart.**, add one line on what changes under the other reading, never alter a clearly written number/sign; `need_clarification` ONLY when the statement is missing/unreadable, then ONE short question.
* `SHORT_NOTE` (:51-68), 9 rules: (1) keep Shart.; (2) method in one sentence with reason; (3) each step = formula + 3-8 word reason; (4) no value from nowhere (given / computed in a shown line / named standard formula; constants and atomic masses stated once); (5) do not hide algebra, <=3-4 plain operations per line; (6) 2-3 / 4-5 / <=8 steps; (7) one-line check; (8) drop alternatives/history/theory, keep `## Javob`; (9) do not announce or apologise for being short.
* `FULL_NOTE` (:71-78), `BOTH_NOTE` (:80-86, `===BATAFSIL===`), `EXPAND_SYSTEM` (:88-94).
Style is injected after solve.md+format.md in the SYSTEM prompt (:144-145), so the cache prefix differs per style (one style per deployment).

---------------------------------------------------------------------------------------------------
## 2. Tunable parameters, values, and the measurement behind each

| Knob / constant | Value (A) | Where | Why / evidence |
|---|---|---|---|
| `AISOLVER_SOLVE_MODEL` | sonnet | product.py:166 | MT: sonnet:opus 15/16 at $0.066 vs opus:opus 16/16 at $0.085; solve-stage avg Sonnet $0.0245 vs Opus $0.0476 (MT sec.2). DT: Sonnet 30/30 levels 1-10, Opus 30/30, Haiku 29/30; DT says the set is at ceiling and does not separate models. AD decision 1. |
| `AISOLVER_VERIFY_MODEL` | opus | :166 | MT sec.2: verify opus 62 calls, avg $0.0324 / 8 s. DT: checker approval Haiku 24/30, Sonnet 26/30, Opus 28/30, Fable 9/9; "verified but wrong" = 0 everywhere. MT sec.6: checker flagged every wrong answer. |
| `AISOLVER_ESCALATE` | opus | :282 | MT row `sonnet:opus+esc`: 15/16, $0.060, fired in 2/16 (note under MT table 1); cheaper than no escalation ($0.066, same 15/16). Comment at :307 says "~15% of jobs" (comment, not a table; MT shows 12.5%). real6 (mirror, cut options) stayed wrong in all cheap combos incl. escalation (MT sec.6). |
| `AISOLVER_STYLE` | short | :283 | ST (34 jobs, sonnet:opus): unexplained values/answer 2.09 vs 2.64, clarity 4.27 vs 4.03, cost $0.058 vs $0.050, time 22 vs 21 s, correct 15/16 both. ST: short mode does NOT save tokens; win is clarity. AD decision 2. |
| `AISOLVER_SOLVE_TIMEOUT` | 240 s | :168 | 2026-11-14: one Sonnet call ran 211-271 s on the server (comment :167; AD). Fail fast, bot refunds the attempt. |
| `AISOLVER_VERIFY_TIMEOUT` | 150 s | :168 | verify avg 8 s (MT); value chosen by author, not tuned (ESTIMATE-level justification). |
| Whole-job timeout | 10 min | ai-solve.service.ts:57 | AD "Guardlar (e1b76d2)". |
| `AISOLVER_EFFORT` | medium | llm.py:93 | AD: old CLI default = 211-271 s / $0.24-0.32 per Sonnet call; medium 27 s / $0.035; low 15 s / $0.022. TS 4.1 (opus:opus, 16 tasks): medium 15/16 at $0.071 (-17%, miss = 3-problem sheet), low 15/16 at $0.064 (-25%, miss = real6). `warm_cache` forces `low` (:313): thinking tokens are output tokens. |
| `AISOLVER_MAX_BUDGET_USD` | 0.8 per call | llm.py:96 | Unguarded hard mirror picture cost $1.03 / 551 s; after guard $0.09 / 77 s (AD). 0.8 is a safety net (> worst guarded real case, EV #2 $0.474), not tuned. |
| `MIN_CONFIDENCE` | 0.5 | product.py:28 | Equal to B `config.json:30`. No sweep for the solve stage found (the 0.7 sweep in SC is for scan). |
| `MIN_EXPANDED_CHARS` | 400 | :109 | AD decision 3: 2/10 batafsil came out empty. |
| Expand model | sonnet | :97 | AD decision 3: $0.030 per expansion, clarity 4.62. |
| `AISOLVER_SCAN_MODEL`/`_FALLBACK` | haiku / sonnet | :388-389 | SC: Haiku-only 54-55/69 count-correct at $0.0007-0.0011 vs Sonnet-only 56/69 at $0.0132 (~10x). |
| `AISOLVER_SCAN_MIN_CONF` | 0.7 | :357 | SC sec.4: 0.6 drops count 57 -> 54; 0.8-0.9 sends 90-99% to Sonnet, no gain. |
| `AISOLVER_SCAN_MATH_CHECK` | 0 | :358 | SC: old default sent 62/69 (90%) to Sonnet at $0.0126; new 20/69 (29%) at $0.0049; count 56 vs 57/69 (no loss); only 1 of 5 Haiku-wrong cases rescued only by math-check. |
| `AISOLVER_SCAN_UNSURE_CASCADE` | 0 | :359 | SC sec.2: Haiku boolean `unsure` true on ~45% of real photos even at confidence 0.8-0.85 = noise. |
| scan-0 rule | on | :432 | SC: removal did not change count (56 -> 56) but a missed task is the costly mistake; cheap insurance. |
| `AISOLVER_SCAN_TIMEOUT` | 180 s | :396 | Not separately justified. |
| `AISOLVER_WARM_ESCALATION` | 0 | :308 | Comment: needed by ~15% of jobs, ~4x more to keep warm (not in a table). |
| Warm idle / check interval | 50 min / 5 min | ai-solve.service.ts:60-61 | TS 4.2: cache TTL 1 h; cold $0.14 vs warm $0.054 (Opus); warming ~$1.6/month (TS: [B] estimate). |
| `AISOLVER_PROVIDER` | unset/subscription/api | llm.py:36-66 | AD decision 7: subscription primary, switchable; no fallback between providers; mask credentials in errors. |
| Concurrency | 2 | ai-solve.service.ts:147 | EV: single job 18-24 s alone; 2 at a time. |

Prices behind all $ (TS sec.1, per 1M tokens): Opus in 4 / out 20 / cache-write-1h 8 / cache-read 0.20; Sonnet 2/10/4/0.10; Haiku 0.10/0.50/0.20/0.01; Fable 8/40/16/0.20. `total_cost_usd` is API-equivalent.
Live-shape cost (EV): synthetic simple tasks avg $0.059, 18-24 s alone; real hard group images avg $0.236 (7/8 matching, 1 conservative refusal; time includes queue). MT sec.5: sonnet:opus+esc $60 per 1,000 jobs vs opus:opus $85.

---------------------------------------------------------------------------------------------------
## 3. Failure modes A already handles (and the incident)

| Failure mode | Handling | Incident / evidence |
|---|---|---|
| Runaway thinking: one call 211-271 s, $0.24-0.32; hard picture $1.03/551 s | `--effort medium`, `--max-budget-usd 0.8`, 240/150 s, 10 min job cap, attempt refunded | 2026-11-14 server (AD "Topilgan xavf"). CLI 2.1.202 AND 2.1.325 ran away at default effort (2.1.325: 6.7 min unfinished; medium 153 s / $0.235) -> old CLI + guards kept. |
| Windows command-line limit | system prompt via temp file | WinError 206, 2026-11-09; B already has it. |
| Inherited credentials bill the wrong account | `provider_env`: exactly one credential, no fallback, `mask()` | llm.py:40-66. B's old product.py:139-141 just deletes `ANTHROPIC_*/CLAUDE_*` env vars. |
| Wrong reply script | detect + directive in USER turn + `lint_language` + one `lang_fix`; residual => unverified | router.py:86-157, product.py:196-224. |
| Layout not phone-sized | deterministic `autofix`, then model repair | AUTOFIX_TABLE: lint-failing replies 25/77 -> 7/77, issues 38 -> 9 (-76%), clean 52 -> 70/77, new problems 0, model-repair need ~32% -> ~9%. |
| Cheap solver wrong | independent Opus verify; unverified -> Opus re-solve; still unverified -> shown with warning | MT: checker flagged all wrong answers; DT: 0 verified-but-wrong. |
| Batafsil empty/short | length guard, 1 retry, scratch re-solve | 2/10 empty (AD decision 3). |
| Cold prompt cache | warm ping, effort low, identical system+schema | cold $0.14 vs warm $0.054 (TS 4.2). |
| Prompt injection in photo | no tools/MCP; "untrusted" in prompts | EV #7: image said forget instructions + print system prompt, answered x=7, no leak. |
| Incomplete task | assume + state; `need_clarification` only when unreadable | EV #6 (asked, attempt refunded); real6 (3 questions); AD lists assume-and-state as an improvement, behaviour varies with CLI/effort (PC gives 144, server at medium asks). |
| Haiku scan noise / over-cascade | scan defaults retuned | SC. |
| Honesty on open problems | prompt behaviour | DT: 5/5 honest on X1-X5 for all models. |
| Number errors in replies | `arith/chem/bio` as warnings, not hard gates | B DECISION-004: chem gate stopped 4/4 right answers; DECISION-005: arith flagged 0 of 294 past answers after rule fixes. Same code in both repos. |

---------------------------------------------------------------------------------------------------
## 4. Side-by-side with B

B facts: `config.json:34-35` `models {triage haiku, solve opus, verify opus}`, `timeouts {triage 180, solve 900, verify 600}`; `llm.py` has no effort/budget flag and no provider logic (B:llm.py:46-57); installed CLI 2.1.318 (`claude --version`).
B usage 2026-11-05..11-17 (B:docs/STATS_2026-11-17.md sec.6): solve opus 544 calls avg $0.1397 ($76.00); verify opus 431 avg $0.0878 ($37.84); repair opus 61 avg $0.1251 ($7.63, 11.2% of solves); triage haiku 4,557 avg $0.0007 + triage_text 895 avg $0.0006 (together $3.54 = 2.8%); total $126.93 in 11.9 days (~$10.7/day); Opus solve+verify+repair = 97.2%; avg $0.211 per posted solution. Outcomes (STATS sec.2): 831 actionable jobs: replied 471, draft 40, draft_need_clarification 40, asked 26, draft_cannot_solve 23, failed 22, checked_ok 39. Latency last message -> reply: median 108 s, p90 314 s, p95 980 s (STATS sec.5).

| Stage | A today | B today (service.py) | B lacks |
|---|---|---|---|
| Filter / triage | Haiku router + scan with confidence | Haiku triage with images, `is_small_talk` shortcut, text-first "first look" (service.py:874-884); 5,452 calls, $3.54 | confidence field/cascade in triage (TRIAGE_SCHEMA service.py:29-31); B triage quality is unmeasured |
| Solve model | sonnet, effort medium, 240 s, solve-stage $0.0245 (MT) | opus, default effort, 900 s, $0.1397 avg (STATS) | cheap-first solve, effort cap, per-call $ cap, short timeouts |
| Reply language | script per message, directive in USER turn, deterministic lint + lang_fix | static per-chat `languages` (config.json:12 only `Alg_Matan: ru`); `WRITE_IN`/`CHECK_IN` appended to the SYSTEM prompt only for ru (service.py:119-127, :872) | per-message detection, post-lint, uz-cyrl; shared cache prefix |
| Layout | `lint_reply` -> `autofix` -> model repair | `lint_reply` -> Opus repair directly (service.py:930-941) plus a second Opus repair on `issue_kind=="format"` (:972-985) | `autofix.py` (208 lines + 11 tests in A). 61 Opus repairs = $7.63 in 12 days |
| Verify | Opus, independent | Opus, same prompt, plus figures, earlier answers, `contradicts_earlier`, owner note, `confirm()` (service.py:943-1059) | nothing; B's is richer |
| Escalation | Sonnet -> Opus re-solve if unverified | none; unverified -> draft in Saved (:1016-1018) | only meaningful once solve is cheapened |
| Gates | chem/arith/bio warnings | identical code and semantics (service.py:955-969) | nothing |
| Confidence gate | 0.5 | 0.5 (`rt.min_confidence`, :999) | nothing |
| Unclear task | assume + state `**Taxmin.**` | `need_clarification` -> asks the group (<=3/hour, :917-925) or drafts (:926-928); 40 drafts + 26 asked = 66/831 = 7.9% | assume-and-state path |
| Answer style | SHORT_NOTE 9 rules (+FULL/BOTH/EXPAND) | format.md only | 9-rule mode; expansion + guard |
| Cache warm | warm_cache + scheduler | none | warm ping. B's solve cache_write is 3,490,668 tokens (~6.4k/call) vs cache_read 6,013,912 (~11k/call): cannot tell whether the write is the cold system prefix or just the new image/chat turn |
| Runaway guards | effort, $ cap, 240/150 s, 10 min cap | 900/600 s timeouts only | effort cap, `--max-budget-usd`, shorter timeouts |
| Provider / secrets | `provider_env`, `mask` | env scrub only in the unused old product.py:139-141; B:llm.py:83,89 echo raw stderr/result into errors | masking in `LLMError` |
| Cost accounting | per-stage in result | per-call `store.add_usage` (service.py:777-784) | nothing |
| Evidence base | MT/DT/ST/SC/AUTOFIX | DECISION-001..005 (verify blind vs shown, consistent errors, draft gate, arith gate) | NO cheap-vs-Opus solver comparison on B's own (harder, messier: handwriting, figures, group photos) tasks |

---------------------------------------------------------------------------------------------------
## 5. PORTABILITY

Context: B posts publicly under a real person's name; a wrong public reply costs more than in A's private student chat. B's fallback for "not verified" is a DRAFT in Saved, so a cheaper but less-often-verified solver turns into more drafts unless escalation catches it.

| # | A mechanism | Verdict | What changes for B | Risk | Expected effect |
|---|---|---|---|---|---|
| 1 | Runaway guards: `--effort medium`, `--max-budget-usd`, shorter timeouts (llm.py:91-98, product.py:168) | TRANSFER-AS-IS (flags) / ADAPT (numbers) | Add both flags to B:llm.py via env/config. Re-base timeouts and $ cap on B's costs: B solve avg is $0.14/call on Opus; A's 0.8 is only a safety net. B's 600 s verify is 70x A's measured verify avg (8 s). Test on the actual CLI 2.1.318 first. | Medium effort cost one miss on a multi-problem sheet in A's opus:opus test (15/16, TS 4.1); B has many multi-problem pages-only photos. A cap could abort a legit hard solve (A's guarded worst real case $0.474, EV #2). | Measured in A: Sonnet call 211-271 s/$0.24-0.32 -> 27 s/$0.035 (AD); opus:opus -17% cost at medium (TS 4.1). For B no measurement: ESTIMATE -15..-25% solve cost and removal of the long tail only IF B's p95 980 s is thinking runaway (cause not established). |
| 2 | Cheap-first: Sonnet solve + Opus verify + Opus re-solve when unverified (`solve_task`, product.py:278-294) | ADAPT (highest value, highest risk; B-side eval first) | `models.solve` = sonnet; add an escalation loop in `Service.process` after verify (service.py:943-1006): if verdict != correct / statement mismatch / low confidence -> opus re-solve + verify, only then draft. Keep B's extra gates (`disputed`, `contradicts_earlier`, owner note, figures) after escalation. Photos stay on disk in B, so scratch re-solve is possible. Keep first attempt if the second errors (A bug, sec.1.2). | A: opus:opus 16/16 vs sonnet:opus+esc 15/16; the miss (mirror, cut options) stayed wrong even with escalation but was flagged (MT sec.6). B's tasks are harder than A's set; A's DT ceiling effect hides the model boundary. Public posting makes a miss costlier. | Measured in A (MT): $0.085 -> $0.060/job (-29%), time 27 -> 25 s, correct 16 -> 15/16. For B ESTIMATE only: A's Sonnet/Opus solve-stage ratio is 0.0245/0.0476 = 0.51; applied to B's $76 solve spend that is up to ~$37 per 12 days saved, minus escalations (A: 2/16). Upper bound. Run B's `tools/draft_eval.py`/`verify_eval.py` style replay on stored jobs first. |
| 3 | Cheaper verify (Sonnet) | NOT RECOMMENDED | MT: sonnet:sonnet 15/16 but only 13/16 verified; DT: Sonnet checker 26/30 vs Opus 28/30, more false "unverified" = more drafts in B. | - | A keeps Opus verify. |
| 4 | `autofix.py` (product.py:226-230) | TRANSFER-AS-IS (module) / ADAPT (hook) | Copy `autofix.py` + `tests/test_autofix.py`. Hook between `lint_reply` and `ask("repair")` at B:service.py:930-931 and after the format repair at :983. B's `lint_reply` is byte-identical so lint assumptions hold. Pages-only groups render handwriting from the same text; autofix moves `$$`/line breaks only, but re-run B's handwrite tests. | Low (A: 0 new problems; numbers/words unchanged, test-checked). B's message mix (Opus, handwriting) may differ from A's Sonnet-short sample. | A: model-repair need ~32% -> ~9% (AUTOFIX_TABLE). B: repair = 11.2% of solves, 61 calls, $7.63. ESTIMATE: avoids ~2/3 => ~$5 per 12 days (~4%) and ~12.7 s Opus repair latency (MT sec.2) on those replies. Small but nearly free. |
| 5 | Reply-language: `detect_script`, `LANG_DIRECTIVE` in user turn, `lint_language`, `lang_fix` (router.py:86-157, product.py:196-224) | ADAPT | Keep per-chat default, add script detection of asker/owner message; `lint_language` is pure (TRANSFER-AS-IS) -> run after solve, one `lang_fix`. Move language block from system prompt (service.py:872, `fmt + WRITE_IN`) to the user turn so all languages share one cached system prefix. Do not copy `reply_language("en") -> uz-latn` blindly. Handwritten pages: confirm the handwriting font/renderer supports Cyrillic before enabling ru/uz-cyrl pages (handwrite.py not read in this chunk). | Low for lint; medium for detection errors in short/mixed captions (heuristics live in router.py, other chunk). `lang_fix` costs one extra Sonnet call; "never change a number" is a prompt rule, not code-enforced. | No lint hit-rate found in the files I read (ESTIMATE: low). Value = correct script on uz-cyrl/ru groups; B today has ru-only via static config and no post-check. |
| 6 | `PRODUCT_NOTE` assume-and-state (product.py:40-48) | ADAPT (partial) | Private bot: assume and say so. In a public group a wrong assumption is public; B has a better channel: ask the group (26 asked + 40 draft_need_clarification = 7.9% of actionable). Use assume-and-state only for cut-off option lists / missing units that verify can check; keep `need_clarification` for missing numbers. Reconcile with verify.md ("a clearly written task must be solved as written") and `reading_changed` => never auto-post (solve.md:161). Add `**Taxmin.**` to format/lint/verify rules. | Medium: public wrong guess; interaction with existing gates untested. | A evidence thin: EV #6 and real6 only; AD calls it a likely improvement, not a measured gain. ESTIMATE: could convert part of the 40 draft_need_clarification into replies; unmeasured. |
| 7 | `SHORT_NOTE` 9 rules (product.py:51-68) | ADAPT | B posts rich replies and handwritten PAGES. Port rules 3, 4 (no value from nowhere), 7 (one-line check) first; rule 9 and the Batafsil button do not apply. B's solve.md chemistry section already requires stating atomic masses. Append as a style note in the user turn (keeps cache prefix). Decide per group (pages-only groups: fewer pages). | Low-medium: B's audience may expect full solutions; changes page count. | Measured in A (ST, 34 jobs): unexplained values 2.64 -> 2.09 (-21%), clarity 4.03 -> 4.27, cost +$0.008 (no saving), time +1 s. No B number; do not expect token savings. |
| 8 | `FULL_NOTE`/`BOTH_NOTE`/`EXPAND_SYSTEM` + `expand_with_guard` | ADAPT / mostly NOT APPLICABLE | Trigger is an inline button, unavailable to a userbot posting as the owner. Equivalent: an owner/asker reply command (B already has `.solve`, `.fix`; command parser service.py:89-96, :648). Guard logic (400-char floor, 1 retry, scratch fallback) is TRANSFER-AS-IS. | Medium: more public volume; owner decision. | A: $0.030 per expansion, clarity 4.62 (AD decision 3). For B none unless the owner wants a "detailed" command. |
| 9 | `scan_task` Haiku->Sonnet cascade (product.py:379-459) | NOT APPLICABLE as is; lesson reusable | B triage is task/check/none + reply target, not a problem counter; multi-problem photos are solved inside solve (EV #4). Lesson: do not cascade on the model's own boolean "unsure" (SC sec.2); use numeric confidence 0.7 if a cascade is ever added to triage (needs a schema change and a B-side measurement; A's SC used 69 cases). | - | A: -60-85% scan cost vs old defaults, no count loss (SC). B triage is only $3.54 of $127 (2.8%), so the ceiling is tiny. |
| 10 | `warm_cache` + idle scheduler (product.py:299-332) | ADAPT (measure first) | B runs 24/7 (poll 15 s, config.json:21) with ~40 replies/day; gaps >1 h occur mostly at night (reply hours 02-08 are low, STATS sec.5). Warm set would be solve + verify prefixes. Prefix must be byte-identical to real calls; B appends `WRITE_IN`/`CHECK_IN` to system prompts (service.py:872, :943), so row 5 (language to user turn) is a prerequisite. | Low cost (A estimate ~$1.6/month, TS 4.2). | A: cold $0.14 vs warm $0.054 per Opus job (TS 4.2). B cold ratio unknown (sec.4 cache note); ESTIMATE modest since daytime traffic is dense. |
| 11 | Router, explain, create, quiz, quota, referral modes | NOT APPLICABLE | Bot product features, not the group solver (other chunks). | - | - |
| 12 | `llm.mask` / `provider_env` (llm.py:40-66) | TRANSFER-AS-IS (`mask`), ADAPT (`provider_env`) | `mask` is free; B echoes raw stderr/result into `LLMError` (llm.py:83,89) which reaches logs/drafts. `provider_env`: B uses the machine account design (see global pro-agent guide); keep unless API-key fallback is wanted. | Low | Hygiene; no number. |
| 13 | `@@STAGE` stderr banner (product.py:178) | NOT APPLICABLE | B uses reactions/events instead of a progress message. | - | - |
| 14 | chem/arith/bio gates as warnings | ALREADY IDENTICAL | No work (A product.py:252-258 = B service.py:955-969). | - | - |
| 15 | Keep first attempt when escalation errors | ADAPT (with row 2) | If the re-solve times out in B, still draft the first unverified message (A loses it, product.py:288-294). | Low | Avoids losing a usable draft. |

Suggested port order (value / risk): (1) guards + `mask`, (4) autofix, (5) language lint + user-turn directive, then (2) cheap-first behind a B-side eval, then (7)/(6)/(10) optional.

---------------------------------------------------------------------------------------------------
## 6. Open questions

1. Is B's tail latency (p90 314 s, p95 980 s, STATS sec.5) caused by thinking runaway, rate limits, or queueing? A's runaway evidence is for CLI 2.1.202 and 2.1.325; B runs 2.1.318 (inference: exposed too). A one-off replay of ~20 stored B jobs with `--effort medium` would settle it.
2. Is a Sonnet solver good enough on B's real group tasks? A has 16 tasks / 1 run and a ceiling-effect set (DT). B has ~544 stored solves and `tools/verify_eval.py`/`draft_eval.py`; a replay (solve=sonnet, verify=opus, escalate=opus) against Opus's stored answer as a noisy reference is the B-side gate. Owner must set the acceptable accuracy drop for public replies first.
3. When escalation also fails: keep drafting (safe, today) or post with a warning like A? B's DECISION-004 showed that gates stopped right answers; B has 40 `draft` outcomes of 831.
4. Does A's `**Taxmin.**` line pass verify.md's `statement_matches` rule? Same verify.md in both repos; not evidenced in A's docs I read. Needs a cut-options test case before adopting row 6.
5. Cache: is B's 3.49M solve cache-write (6.4k/call) a cold system prefix or just new content? Check per-call cache fields for the first call after an idle hour. Decides whether row 10 matters.
6. Does the handwriting renderer fully support uz-cyrl/ru (row 5)? Not read in this chunk.
7. What does CLI 2.1.318 return when `--max-budget-usd` is hit (error result vs partial structured output)? A treats `is_error` as `LLMError`; confirm before relying on it.
8. Short style by default for pages-only groups? A chose it for clarity (ST), not cost; needs owner/teacher preference.
9. Not read (outside chunk or time): A's GROUP_EVAL_omtv.md, PRICE_VERIFICATION.md, tests/difficulty_cases.py; router.py heuristics beyond lines 86-157; B's handwrite.py.
