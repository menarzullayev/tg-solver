# DECISION-004: how often is an answer that a gate sent to Saved really wrong?

Date: 2026-11-09
Status: accepted (owner chose "Qoralamalar o'lchovi" after the statistics review)
Follows: the statistics review of 2026-11-09 (dashboard "tg-solver statistikasi")

## Question
The owner wants as few drafts in Saved Messages as possible and is considering a new rule: an answer
that a gate stops (checker not "correct", reading changed, chemistry check, low confidence) goes to
the group anyway, with a warning, and the person asks for a correction if it is wrong. Before deciding,
measure on the real drafts: of the answers each gate stopped, how many were right?

## Cases
Every job whose outcome is `draft` (a gate stopped a solved answer), all time: 22 jobs
(checker 8, reading changed 6, chemistry 4, page rendering 3, low confidence 1). Jobs whose photos are
no longer cached are skipped and counted. `draft_need_clarification` and `draft_cannot_solve` are not
part of this question (no answer was written).

## Method
- **Blind reference.** Each case is solved twice from scratch by the solve model (`opus`) with
  `prompts/verify_blind.md`: it sees the chat and the photos, never the drafted answer. Two runs, so
  that run-to-run variance (DECISION-003) shows up as disagreement instead of a false reference.
- **Judge.** One call per case (`sonnet`) gets the two blind readings and answers, the drafted
  answer, and the checker's own answer when it gave one. It returns: do the two blind runs agree,
  is the drafted answer right / partly right / wrong against them, is the checker's answer right,
  and did the draft read the task the same way. The judge sees text only.
- **Manual pass.** Claude reads every judge verdict against the texts and records each one it
  disagrees with, with a reason. Both counts are reported; the judge's is primary.

## Analysis rule (fixed BEFORE the run)
- A case is **decidable** only if both blind runs are readable and the judge says they agree.
  Undecidable cases are reported as "unclear", never counted as right or wrong.
- Per gate and in total: right, partly right, wrong, unclear; the wrong share among decidable cases
  with a 95% Wilson interval.
- "Partly right" (some parts of a multi-part answer wrong) counts as **wrong** for the decision:
  a warning would have to cover the wrong part.
- Projection: the gate's drafts per day since 2026-11-06 × its wrong share = wrong answers per day
  that would reach groups under "send with warning".
- The rule decides nothing by itself; the owner decides per gate. A gate whose wrong share is
  >= 50% is reported as "keeps its draft" unless the owner says otherwise.
- Failed calls are counted and reported.

## Limits (repeated with the result)
n = 22 at most, 3-8 per gate: intervals are wide. The reference is the same model family as the
solver, so a shared blind spot looks "right". Photos are rebuilt the way the service sends them
(batch, replied-to and the author's recent photos), not read from the trace.

## Affected components
`tools/draft_eval.py`, `tests/test_draft_eval.py`. Untouched: `tgsolver/`. Output:
`~/.tg-solver/eval-drafts/` (outside the repository, private data).

## Result (2026-11-09), rule unchanged
22 cases, 66 calls, 0 failed, $2.87 (pilot $0.10 + run $2.78). Judge (primary):

| Gate | n | right | wrong | unclear | wrong share (95% CI) | drafts/day since 11-06 |
|---|---|---|---|---|---|---|
| checker | 8 | 3 | 1 | 4 | 0.25 (0.05-0.70) | 0.76 |
| reading changed | 6 | 5 | 0 | 1 | 0.00 (0.00-0.43) | 1.26 |
| chemistry | 4 | 4 | 0 | 0 | 0.00 (0.00-0.49) | 0.76 |
| page rendering | 3 | 3 | 0 | 0 | 0.00 (0.00-0.56) | 0.76 |
| low confidence | 1 | 0 | 0 | 1 | - | 0.00 |
| **total** | 22 | 15 | 1 | 6 | 0.06 (0.01-0.28) | 3.53 |

Projection under "send with warning" for all five gates: about 0.2 wrong answers per day in groups.

**Manual pass.** One disagreement with the judge: case 65 (check mode). The final values are right,
but the reply misdiagnosed the student's error, which is the point of a check reply: counted as
partly right, so manually right 14, wrong 2 (0.12 of 16 decidable). Every other verdict holds.

## What the cases show (not part of the rule)
- **Chemistry: 4 of 4 stops were false alarms.** Two are already gone in today's code (3ac757a,
  7c82139). Two still fire: `C_M(AgNO_3)=0,5 mol/l` is read as the molar mass M(AgNO_3) (KIMYO_S_A
  951531), and the task's own unbalanced scheme ("tenglamani tenglashtiring") plus oxidation-state
  arrows `S^{-2}→S^{+6}` are checked as if they were equations (Kimyo_Sertifikat_Chat 785030).
- **Checker:** two of its "incorrect" stops (cases 117, 164) were about an incomplete **Shart.**
  section while every answer was right; one (65) about the explanation; one real error (1538: ranges
  missing for 40 and 41).
- **Reading changed:** 5 of 5 decidable drafts agree with both blind runs. The blind runs are the same
  model family, so a shared misreading of a photo would look right here.
- **Page rendering:** 3 of 3 right; the stop was only about drawing a formula on the page.
- Case 1566 is "unclear" only because one blind run marked one of four problem sets UNREADABLE; the
  judge found the draft right on the readable sets.

## Owner's decisions (2026-11-09, after the result)
- **Chemistry:** the two false alarms are fixed (`C_M(...)` is not a molar mass; a statement that asks
  for balancing and oxidation-state arrows like `S^{-2}→S^{+6}` are not checked as reactions), and an
  answer that still fails the chemistry check goes to the group with a warning.
- **Reading changed:** goes to the group with a warning that it was solved as the **Shart.** above
  reads. A bare confirmation ("To'g'ri ✅") on a changed reading still drafts: it has no **Shart.**.
- **Checker:** `issue_kind` splits its complaints. "format" (every value right, only the presentation
  wrong) is repaired and posted; "answer" still drafts. Re-checking the 8 checker drafts with the new
  field: 117 format, 65 / 1538 / 10 / 238 answer, 164 / 489 / 825 now "correct" (run-to-run variance), $0.85.
- **Page rendering:** the owner asked why a formula cannot always be drawn. All 8 formulas the log ever
  showed as plain text now render; the last cause (a `$$...$$` block with a ✅ on its line) is fixed.
- Every other gate (statement mismatch, contradiction, repeated dispute, drawing request, lint,
  confidence) still drafts, and a draft stopped by one of them also names the warning gates.
