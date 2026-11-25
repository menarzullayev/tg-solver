# DECISION-020: short conditions with one reading are answered, refused pictures are kept (2026-11-26, owner)

## Decided (owner)
1. A request whose only gap is a unit or the wording of a standard task with exactly one reading is answered (recommended).
2. `IMAGE_PROCESS_FAILED`: observe only (the recommendation was re-encoding plus the retry queue). The cause is unknown: it came back at
   14:01 on 22 Nov after the JPEG change of 78d6cf6, so that change is not proven to be the fix.
3. The reply chain of DECISION-019 is not extended past the first photo (the recommendation was one more).
4. No control step for hand-made solution sets (the recommendation was a skill with a checking script).

## Implemented
- prompts/solve.md "Short condition with one standard reading"; prompts/verify.md: such a reply is not a statement difference. A missing unit
  is never picked: the result is given for each usual unit. Opus verification and every gate stay.
- tgsolver/rejected.py: the sent and source pictures with case.json go to `<data_dir>/rejected/` (newest 30 cases); sending is unchanged.

## Verified
- tests/test_rejected.py.
- Sonnet solve + Opus verify on 8 real requests: drafts 6 and 13 solved and confirmed; 8, 14, 18, 42, 47, 48 stay need_clarification.
  One run, context rebuilt by hand.

## Known risk
A condition recalled from memory can differ from the real task; the answer is right for the text, not for the exam.
