# M1: offline 3-arm A/B of the solver model

Generated 2026-11-17 16:29. Aggregates only: no message text, names or usernames; cases are named by their job number in state.db.

## Design

- **A** opus solve (default effort) then opus verify (today's production flow).
- **B** opus solve with `--effort medium` then opus verify.
- **C** sonnet solve (`--effort medium`), opus verify; if the checker does not confirm (or sonnet returns no solution), opus re-solves (default effort) and opus verifies again.
- Same system prompts (`prompts/solve.md`, `format.md`, `figure.md`, `verify.md`), same SOLVE/VERIFY schemas, same chat context and photos as `service.process`. The stored triage of each job is reused, so every arm gets the same hint.
- Sample: 59 real jobs (outcome replied, checker `correct`, no drawing), stratified by subject and photo/text; per-call caps: solve $1.0, verify $0.6. Runs completed: run 1 = 177 pipelines, run 2 = 60.
- Cost: pipelines $34.05 + judge $1.55 = **$35.60** (API-equivalent USD reported by `claude -p`, cap $45).

## Limits that apply to every number below

- **Circular reference.** The reference is the answer we posted (and the checker, itself an opus, confirmed it): agreement with it means "same as before", not "correct". An arm that is more right than the posted answer is scored as a miss.
- Pipelines are scored on the final answer only. Drawings are not rendered (the checker is told no drawing accompanies the reply), the lint/repair step is skipped and the owner's `.solve` note is unknown.
- Comparison: numbers as a multiset of values (notation, order, 0.2% rounding); option letters; everything else, and every numeric disagreement, by one Sonnet judge call per pair (judge sees the stored task reading, never a verdict).
- Intervals are Wilson 95% on the pipeline count, treating runs as independent; runs of the same job are NOT independent, so the true uncertainty is wider. The sample is the jobs that were answered and confirmed, so hard tasks the service drafted or skipped are under-represented.

## Per arm

| Arm | pipelines | reference match (Wilson) | verify-confirmed (final) | escalated | errors / timeouts | not solved | mean cost $ | total $ | median wall s |
|---|---|---|---|---|---|---|---|---|---|
| A | 79 | 65/76 = 86% (76-92) | 71/79 = 90% (81-95) | - | 1 / 0 | 2 | 0.172 | 13.62 | 34 |
| B | 79 | 66/76 = 87% (77-93) | 73/79 = 92% (84-96) | - | 1 / 0 | 2 | 0.145 | 11.45 | 33 |
| C | 79 | 60/77 = 78% (67-86) | 77/79 = 97% (91-99) | 5/79 | 1 / 1 | 1 | 0.114 | 8.98 | 28 |

Arm C: the checker confirmed the sonnet solution at the first look in 73/79 = 92% (84-96); the rest were re-solved by opus.

## Paired against A (reference match, same job and run)

| Pair | both match | only arm matches | only A matches | neither | exact McNemar p |
|---|---|---|---|---|---|
| B vs A | 61 | 5 | 4 | 6 | 1.00 |
| C vs A | 59 | 1 | 6 | 10 | 0.12 |

## Per subject (reference match)

| Subject | jobs | A | B | C |
|---|---|---|---|---|
| chemistry | 26 | 30/31 | 29/31 | 29/31 |
| math | 10 | 8/15 | 11/15 | 5/15 |
| other | 17 | 17/20 | 16/20 | 16/21 |
| physics | 6 | 10/10 | 10/10 | 10/10 |

| Input | A | B | C |
|---|---|---|---|
| text only | 22/31 | 24/31 | 19/32 |
| with photo | 43/45 | 42/45 | 41/45 |

## Agreement of final answers

Noise floor = the same arm run twice on the same job. Cross = different arms, run 1.

| Comparison | pairs | agree (Wilson) | programmatic only (agree / diff / unknown) |
|---|---|---|---|
| noise A1 vs A2 | 19 | 15/19 = 79% (57-91) | 8 / 11 / 0 |
| noise B1 vs B2 | 19 | 16/19 = 84% (62-94) | 10 / 8 / 1 |
| noise C1 vs C2 | 19 | 15/19 = 79% (57-91) | 10 / 8 / 1 |
| cross A vs B | 57 | 47/57 = 82% (71-90) | 28 / 26 / 3 |
| cross A vs C | 57 | 46/57 = 81% (69-89) | 25 / 29 / 3 |
| cross B vs C | 57 | 47/57 = 82% (71-90) | 24 / 30 / 3 |

Pairs still without a judge verdict: 0.

## Cases that disagree (job numbers)

- run-to-run noise (same arm, two runs): [100, 265, 280, 1472, 5743]
- between arms (run 1): [84, 100, 154, 265, 280, 1472, 3392, 4106, 4448, 4701, 5297, 5726, 5743]
- A differs from the stored answer in at least one run: [84, 100, 200, 265, 280, 1472, 4106, 5743]
- B differs from the stored answer in at least one run: [84, 265, 1472, 2423, 3392, 5726, 5743]
- C differs from the stored answer in at least one run: [84, 100, 154, 200, 265, 280, 1472, 1727, 3392, 4089, 5297, 5743]
- all three arms differ from the stored answer: [84, 265, 1472, 5743] (a reference error or a hard/ambiguous task is more likely than three arms failing alike)


## Reading of the result (orchestrator, 2026-11-17)

- **B (opus, effort medium) is not measurably different from A**: reference match 87% vs 86%, paired 5 vs 4 (McNemar p = 1.00), cost -16% ($0.145 vs $0.172 per pipeline), same wall time. `effort medium` is already live (DECISION-006 T1); M1 gives no reason to take it back.
- **C (sonnet first) saves -34% ($0.114) and is 6 s faster, but its reference match is 78%** (paired 1 vs 6, p = 0.12, not significant but one-sided). Subject split: chemistry 29/31 and physics 10/10 equal A; **math 5/15 vs 8/15 (A) and 11/15 (B)**; text-only 19/32 vs 22/31. Only 5/79 pipelines escalated, so the opus checker confirmed 92% of sonnet's first answers.
- **C's verify-confirmed rate (97%) is HIGHER than its reference match (78%)**: the checker accepts answers that differ from the posted one. Either the posted answers are not the truth (circular reference) or the checker anchors on the reply it is shown (DECISION-002/003 studied this). This measurement cannot tell which.
- **Noise floor is as large as the effects**: the same arm run twice agrees on only 79-84% of jobs, so differences of a few points between arms are not resolvable with n = 59 jobs.
- Not done: 2nd pass stopped by the owner at 60 pipelines (budget/time); no drawings, no lint/repair step; hard tasks that the service drafted or skipped are under-represented; jobs 84, 265, 1472, 5743 differ from the stored answer in ALL three arms (reference error or hard task), job 5711 failed in all arms (A, B hit the $1 cap, C timed out at 900 s).

Cost projection from the 12-day spend ($122 Opus: solve 76, verify 38, repair 8): B ~ -$20 per 12 days (~$50/month, already live); C would add ~ -$22 per 12 days more (~$55/month) if it kept A's quality, which this sample does not show for math.
