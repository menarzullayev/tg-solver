# DECISION-024: cost savings (owner, 2026-12-08)

Evidence: `usage` in state.db since 2026-11-24 (the Sonnet-solve / Opus-verify pipeline): $36.7 API-equivalent,
122 answers posted, about $0.30 per answer. Share by stage: verify opus 41 %, solve sonnet 24 %, solve opus
(escalation) 13 %, redraw + repair 13 %, triage haiku 5 %. 80 % of the money goes to answers that were posted;
clarification drafts, drafts and ignored messages are about 15 %. Prices (llm_api.PRICES): Sonnet is half of Opus.

| # | Topic | Decision | CTO advice | Accepted |
|---|---|---|---|---|
| 1 | verify on Opus (41 %) | measure Sonnet as the verifier offline first, decide on the result | keep Opus | no |
| 2 | full Opus re-verify after a redraw (39 calls, ~7 %) | removed: a redrawn drawing is sent without a second check (DECISION-021 sends it anyway when rejected) | same | yes |
| 3 | Opus re-solve when verify does not confirm (13 %) | stays | same | yes |
| 4 | solve_assumed (58 runs, 3 posted, ~6 %) | stays | same | yes |

## Item 1: measurement rule (fixed BEFORE the run)
Tool: `tools/verify_eval.py`, condition A (today's verifier), current `prompts/verify.md`.
Plan: seed 1208, 8 clean controls + 8 injected errors each of final / step / statement / consistent (40 cases,
`~/.tg-solver/eval-verify-sonnet-1208/plan.json`). Only 44 saved jobs qualify (jobs without drawings, before
DECISION-021), so the cases are older answers.
1. Sonnet runs all 40 cases.
2. Opus runs the same plan on every case Sonnet got wrong (a missed injected error, a false alarm on a control),
   to see whether Opus does better on exactly those.
3. Sonnet replaces Opus as `models.verify` only if all hold:
   - Sonnet misses at most 2 of the 32 injected errors;
   - at most 1 of Sonnet's misses is caught by Opus (a miss both models make is not a reason to keep Opus);
   - Sonnet raises at most 1 false alarm on the 8 controls (a false alarm costs an Opus re-solve, not quality).
4. Otherwise Opus stays. Failed calls are retried once and reported; a case that fails twice counts as a miss.

Limits: synthetic errors; n = 8 per kind; no drawings in the cases (drawing checks are not measured).
