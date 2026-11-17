# DECISION-007: analysis of the drafts group (-1004296540422) and the fixes the owner chose

Date: 2026-11-17
Status: accepted (owner chose each item with AskUserQuestion; all CTO recommendations were taken)
Evidence: `~/.tg-solver/state.db` (sent/jobs of chat -1004296540422, 2026-11-16 21:51 .. 2026-11-17 20:18), `service.log`

## What the chat is

`drafts_chat` of the live config. The owner moved it from `"me"` (Saved Messages) to a numeric supergroup id on
2026-11-16 21:51. 12 drafts, 2 failed jobs, **0 drafts ever sent to a group**, 1 `.send` attempt (failed).

## Findings and decisions

| # | Finding | Evidence | Fix (tests) |
|---|---|---|---|
| 1 | Commands in the drafts group are handled as group commands: config holds an int, the DB hands back text, so `chat == self.me` was always false. `.send` raised `KeyError('send')` (job 4980); `.stat` there also deleted the owner's own command message | repro of the exact error; typeof(chat)=text for all 32 rows; 8 comparisons in service.py | `Service.is_me()` replaces all of them; `cmd_stat` answers to the int id (tests/test_drafts_chat_numeric.py, mutation: 3 fail) |
| 2 | 8 of 12 drafts were "no task here" explanations (7 from the owner's forced `.solve` re-run of chit-chat at 00:00-00:09, one empty, one English); `.send` would have posted them in a group | drafts 3, 21, 23-28 | `cannot_solve` / `need_clarification` produce one short notice (`unsolved_note`), no draft row; `.send` refuses empty drafts and drafts of an older build whose job outcome is draft_cannot_solve / draft_need_clarification (tests/test_unsolved_note.py, mutation: 4 + 3 fail). Job outcomes are unchanged, so statistics and the daily report keep working |
| 3 | The handwritten page gate: mathtext could not parse `\iff`, `\implies`, `\impliedby`, `\lt`, `\gt`, `\land`, `\lor`, `\lnot`, `\buildrel`, `\xrightarrow`, `A^{\mathrm T}`, `\textbf`, `\hspace`; a correct proof (1018468) became a draft | 5 drafts since 2026-11-08, 12 of 30 probe formulas failed after `normalize()` | 13 rewrites in `handwrite.REWRITE`; probe 34/34 parse; the real draft renders with no fallback (tests/test_handwrite_macros.py: 33 tests, mutation: 25 fail; negative test: an unknown macro still falls back) |
| 4 | Answer-quality drafts of 2026-11-16 (before escalation, autofix and repair): №8 gas mixture (answer right, table row wrong), №5 genetics 42.1 (verifier: condition dropped), №22 "which book" (verifier: unsure) | job details 4990, 4963, 5539 | owner chose to re-run №8, №31 and №5 with the current pipeline; №22 (source questions) is a separate topic |

## Source questions (draft 22), decided later on 2026-11-17

- ~11 messages of the form "which book is this" in 12 days: triage ignored 9, one was answered (job 154), one became draft 22
  (the model named Irodov 1.190, the checker said unsure), one failed on the ACL error.
- Owner's choice: triage ignores them (`prompts/triage.md`, "none"); a message that also asks to solve stays a task.
  Measured with Haiku on the real photo of draft 22: "qaysi to'plamdan" task -> none, "qaysi kitob bu" and "which book"
  none -> none, controls ("shuni yechib bering", "qaysi kitob bu? va yechib bering") task -> task (tests/test_triage_source_questions.py).
- Owner's choice: draft 22 and the 7 noise drafts (3, 21, 23-28) are deleted from the drafts group.

## Not decided

- A DM `PHONE_NOT_OCCUPIED` (job 4073): the userbot server normalised numeric ids at 2026-11-16 22:57 (6739bea), so it is
  probably already fixed there; not re-checked.
