# DECISION-011: fewer drafts: step errors are mended, cosmetic statement differences are warned (2026-11-20, owner)

## Measured (state.db, 2026-11-09 .. 11-20)
- 356 replies posted, 28 drafts to Saved (~7 %, 2-3 a day; 18 Nov: 4, 19 Nov: 1). Another 28 "cannot solve / need clarification" are short notes since DECISION-007, not drafts.
- 18 verifier/reading/drawing drafts read one by one: 11 real errors or real misreadings (kept as drafts), 4 "final answer right, one step / table row / side claim wrong", 1-2 cosmetic statement differences (`4Fe(OH)3` written for `Fe(OH)3`), 3 drawing requested but the drawing failed, 1 unverifiable source.
- `stale` 68 (65 at the 2026-11-19 23:37 restart after ~10 h downtime) and `failed` 18 (all old infrastructure faults) are not drafts.

## Decided (owner)
1. Verifier `issue_kind` gains "step" (answer right, reading right, method right; ONE local mistake). Such a reply is mended by the repairer (one mistake, nothing else touched) and checked AGAIN; only a fully "correct" second check posts it, otherwise it drafts as before; on the first (Sonnet) pass an unmended step error escalates to Opus. Config `step_repair` (default true).
2. Verifier field `statement_difference_matters`: a statement that differs from the photo but changes no result goes out with the existing reading warning (which now sits at the top of the page, DECISION-010) instead of drafting; a difference that matters still drafts; a missing flag counts as "matters". Config `cosmetic_statement_ok` (default true).

## Measurement of the mending (text only, the photos are gone; real prompts and models: opus verify, sonnet repair)
| job | before | after the repair | lines changed |
|---|---|---|---|
| 2585 (table row A2B5) | incorrect / step | correct | 2 of 48 (the wrong row only) |
| 4990 (table row A2B6) | incorrect / step | correct | 2 of 50 (the wrong row only) |
| 3916 (Q-R = d+2) | correct (the verifier missed it this time) | correct | 2 of 156 (d+2 -> d+1) |
| 2724 (false "gases do not react") | correct (missed) | correct | 2 of 45 (the claim reworded) |
The verifier reproduced the "step" classification in 2 of 4 runs: it is not deterministic, so some step errors still get through unflagged; the repair itself changed only the wrong spot every time.

## Cost
A mended reply costs one Sonnet repair and one extra Opus check (about as much as one more verify). Expected volume: 4 of 356 replies.

## Tests
`StepRepairTest`, `CosmeticStatementTest` in `tests/test_guards.py`; two first-pass cases in `tests/test_escalation.py`.
