# DECISION-006: transfer of proven Oliy Matematika TV logic into tg-solver

Date: 2026-11-17
Status: accepted piecewise (owner chose each item with AskUserQuestion)
Evidence: docs/transfer/chunk1..6 + README_transfer_matrix.md, docs/STATS_2026-11-17.md

| Item | Owner's choice | CTO recommendation was | Measurement |
|---|---|---|---|
| R1 infra errors: requeue with backoff, 2 h, then stale + ONE summary alert | requeue 2 h | same | count of requeued/dropped per day |
| R2 health alerts (loop silence, >=3 infra errors/10 min, unplanned restart, daily cost > $20, 24 h with 0 replies), 1 per type/hour, "recovered" notice, daily 09:00 report | all 5 + report | same | alerts/day, MTTR |
| T1 run-away guards: --max-budget-usd (solve 1.0 / verify 0.6 / triage 0.05), timeouts solve 300 / verify 180, **--effort medium now** | budget+timeout+effort medium NOW | budget+timeout now, effort after A/B | cost/solve, p95 latency, failure rate; effort effect also in M1 |
| T6 two workers: solve/verify parallel, one group's jobs serial, sends serialized under one lock, send_gap kept | 2 workers | same | median/p95 latency, FloodWait count |
| T4 port autofix.py + Sonnet repair + live counters (lint error / autofix fixed / repair needed) | as recommended | same | repair rate before 11.2% |
| T7 language directive to the user turn + lint_language + lang_fix (Sonnet) + counter | as recommended | same | wrong-script replies |
| T8 assume-and-state **posted to the group with a visible `**Taxmin.**` line now** | immediate group posting | stage 1 draft-only | acceptance by later owner action (.undo / .fix), questions/hour |
| T9 triage Haiku vs Sonnet: M3 offline measurement first (~300 stratified, Opus labels) | M3 first | same | missed real tasks, false jobs, cost |
| T10 keep photos of actionable jobs 30 days, ignored 24 h; copy the 135 frozen cache files for measurement (local only) | as recommended | same | disk MB/day |
| T11 personal medical/legal guard | NOT adopted | triage flag + regex to drafts | - |
| M1 solver model: 3-arm offline A/B (Opus / Opus+effort medium / Sonnet -> Opus verify -> Opus re-solve), ~60 tasks x 2 runs | A/B first | same | match rate, verified rate, cost, time |
Not transferred: quota, Pro, referral, onboarding, guest, topics, buttons, chatter replies, quiz, daily, create, explain.
Correction: the "deleted replies 2.5%" figure in STATS is the owner's own `.undo`, not a group signal.
