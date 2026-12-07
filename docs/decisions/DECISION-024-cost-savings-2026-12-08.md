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

## Item 1: result (2026-12-08 04:40-04:50)
Sonnet, 40 calls, $0.87 (`~/.tg-solver/eval-verify-sonnet-1208/`): final 8/8, step 8/8, consistent 7/8,
statement 6/8 caught; false alarms on controls 3/8. Opus on Sonnet's 6 wrong cases, 6 calls, $0.29
(`~/.tg-solver/eval-verify-opus-1208/`):

| Case | Kind | Sonnet | Opus |
|---|---|---|---|
| TVfizika_group_216087 | statement | missed | missed |
| TVfizika_group_216089 | statement | missed | missed |
| Ozodbek_ximik11_156243 | consistent | missed | missed |
| kimyodan_masalalar_guruh_2642723 | control | false alarm | correct |
| Ozodbek_ximik11_157508 | control | false alarm | false alarm |
| Ozodbek_ximik11_157505 | control | false alarm (unsure) | false alarm (unsure) |

Against the fixed rule: misses 3 > 2 (fails); misses caught by Opus 0 <= 1 (holds); false alarms 3 > 1 (fails).
**Verdict: Opus stays as the verifier.** Seen but not part of the rule: Opus missed the same three errors and
raised two of the same three alarms; on these cases Sonnet was worse only by one false alarm. The rule's
absolute limits, not a gap between the models, decided the outcome.

## Item 1b: paired run (owner, 2026-12-08; rule fixed BEFORE the run)
Opus runs all 40 cases of the same plan (the 6 above are reused). Sonnet replaces Opus as `models.verify` only if
both hold, counted on the 40 paired cases:
- injected errors Sonnet missed and Opus caught minus those Opus missed and Sonnet caught: at most 1;
- controls Sonnet flagged and Opus passed minus those Opus flagged and Sonnet passed: at most 1.
Otherwise Opus stays. A call that fails twice counts against the model that failed.

## Item 1b: result (2026-12-08 05:05)
Opus, 40 calls, $1.77: final 8/8, step 8/8, consistent 7/8, statement 6/8, false alarms 2/8. Paired with Sonnet:
errors only Sonnet missed 0, only Opus missed 0; false alarms only Sonnet raised 1 (kimyodan_masalalar_guruh_2642723),
only Opus 0. Both conditions hold. No failed calls. Cost per call in the run: Sonnet $0.022, Opus $0.044.
**Verdict: Sonnet becomes the verifier** (live `config.json` `models.verify` = "sonnet", 2026-12-08; backup
`~/.tg-solver/config.json.bak-20261208-d024`). Escalation stays on Opus (item 3). Not measured: drawing checks.
Watch after the switch: `escalated_unconfirmed` per answer (was 8 of ~120) and answers removed or disputed.
