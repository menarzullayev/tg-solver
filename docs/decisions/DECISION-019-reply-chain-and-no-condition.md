# DECISION-019: reply chain up to 5 messages, debates with no condition stop at triage (2026-11-26, owner)

## Measured
63 `draft_need_clarification` jobs of 72 h (two exam days), read one by one: `~/.tg-solver/analysis-20261126/REPORT.md`.
37 have no condition in the text or photo, 11 depend on a PDF, 3 had enough data. A member's message between the question and the
task cut the reply chain.

## Decided (owner)
1. Follow a reply chain up to 5 messages; stop at the first photo or the first answer of ours.
2. PDFs stay unread (the recommendation was to read one when a task in it is asked for).
3. A debate with no condition stops at triage, no draft (the recommendation was one summary a day).
4. Switched on after the tests, without a shadow run (the recommendation was 3 days of shadow).

## Implemented
- `Store.upstream`; `Service.process` adds its ids to the replied ones (`trace["reply_chain"]`), config `reply_depth` (5).
- Triage gets the line "Material found for this request: N photo(s), M earlier answer(s)"; prompts/triage.md has the rule, reason starts
  with "no condition:", counter `stopped_no_condition`. The job stays `ignored` with its reason in the log.

## Verified
- tests/test_reply_chain.py. Chain on the 63 drafts (read-only): new material for 6 (17, 19, 23, 27, 53, 58).
- Not helped: 3 and 4. Their direct reply is already a photo, and the rule stops at the first one.
- Haiku on real text-only requests: 6 of 8 debates stopped, 6 of 6 tasks kept, 13 of 14 answered requests kept; the 14th (105876) was
  "none" without the new rule's reason. One run, small sample, context rebuilt by hand.

## Known risk
A stopped request is seen only in the log and in jobs. Deploy code and prompt together: prompts are read from disk at every call, so an edited
prompt is live at once, while code needs a restart.
