# DECISION-012: no clarifying questions, no comments about options or books (2026-11-23, owner)

## Measured (state.db + jobs, 2026-10-11 .. 11-23; data and report in ~/.tg-solver/analysis-20261123/)
- 49 questions asked to groups (all since 6 Nov): 43 ask for an unreadable image, 6 about content. Only 18 (37 %) were followed by a
  member answer; 10 clusters hold 21 questions asked 2-4 times within an hour (Ozodbek_ximik11, 22 Nov 17:43/17:46/17:48).
- About 20 % of 885 reply messages carry own commentary: "shart o'qib bo'lmadi" banner, "options cut off / if D is 30", "send the picture and I will
  solve it", "the book may have a misprint", "not among the options", comments on earlier answers, and unrequested general lessons.

## Decided (owner, answers to the four questions of the discussion)
1. Image does not open or is not visible: silence. No question, no reaction, no text.
2. Condition visible but options missing/cut off: solve from the condition and send the result; the sequence of steps stands on its own;
   no remark about missing options.
3. Questions that make a member defend a number or a source ("Kitobda D kamaytiriladimi?", "30-35 ta A qayerda?", "compare with the book"):
   forbidden. No guessing of misprints; if the result is not among the options the system still gives its own calculation.
4. Without a concrete problem (a general "who knows vectors", "43 ga nima tushdi", "Ho'p") the system stays silent: no question, no general lesson.

## Implemented
- `ask_questions` (default false): the group question path in `Service.process` is closed; a `need_clarification` result is kept in the owner's
  drafts as before (job `draft_need_clarification`). The code stays, switch on with `"ask_questions": true`.
- prompts/solve.md: section "Answer options (variantlar) and what never goes into the reply"; the "ask the person to compare with the book" rule removed.
- prompts/triage.md: a general method request is now "none"; "numbered problem asked of others" and one-word answers are "none".
- Not decided and left as is: the reading banner, the `**Taxmin.**` line of assume-and-state, remarks on earlier answers, the AI footer (agenda items 3/5/6).

## Tests
`NoQuestionsByDefaultTest` (tests/test_clarify.py); the question-mechanism tests run with `ask_questions=True` (tests/wiring.py, test_clarify.py).
Full suite 1510 passed (test_handwrite_delivery's pre-existing JPEG failure deselected).
