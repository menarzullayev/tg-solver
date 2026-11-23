# DECISION-017: look at a request while it settles, wake exactly when due (2026-11-24)

## Question
How can a request in a group be answered in the fewest seconds?

## What the history says (810 posted answers, 2026-10-10 .. 2026-11-24; `tools/latency_report.py`)
End to end (last message of the request -> our reply): median 97 s, p75 141 s, p90 227 s; 0 % within 45 s, 5 % within 60 s,
42 % within 90 s, 66 % within 120 s, 85 % within 180 s.

| Stage (median) | CLI era | API era (2026-11-19 23:37 .. 11-24 04:23) |
|---|---|---|
| pre-triage = event wake + settle 30 s + photo download + triage | 49 s | 37 s |
| solve (+ repair) | 30.5 s | 21.8 s |
| verify | 11 s | 6.7 s |
| post (draw, render, upload, send) | 5.0 s | 3.7 s |
| **end to end** | **99 s** | **74 s** |

- Going back from the API to `claude -p` (2026-11-24 04:23, DECISION-016) costs about 25 s per answer (every call pays the CLI start-up).
- 90 % of all jobs end as "ignored", so speculative model work on every message would waste about ten times the tokens.
- 30 % of the answered requests consist of several messages (photo then text); the gap between their messages has a median of 19 s,
  and in 8.7 % of the answered requests the sender wrote again 10-90 s after the batch: `settle_seconds` cannot simply be cut.
- Earlier decisions that stay: settle 30 s (2026-11-09), verify on Opus (2026-11-08), no parallel workers (no queue exists).

## Decision (owner, 2026-11-24): the cheap and safe part: A + B + D
- **A, exact wake (changed):** event watching already existed (2026-11-10), so this is no longer "stop polling". The loop slept to the
  end of a 15 s long poll, so a request that had settled between two polls started up to 15 s late. Now `Watcher.due(max_wait=...)`
  ends the wait exactly when a request is due (`Service.next_wake`). Config `exact_wake` (default true).
- **B, look ahead:** `pretriage_delay` (default 4 s) after the last message of a request in a watched group, a background run
  (`process(pre=True)`) downloads the photos and asks the triage call. The real job, when the request has settled, takes that triage
  from `Service.pre` instead of asking again (`trace.pretriage = true`, counters `pretriage_done` / `pretriage_used`). The look writes
  nothing a job writes: no job file, no store.finish, no reaction, no statistics; it is used only for exactly the same messages (a
  new message changes the key and the look is simply not used). Not done ahead: private chats, Saved Messages, answers to our
  question, commands, paused service, blocked senders. Config `pretriage` (default true). Cost: a Haiku call per request that settles
  (the same as before) plus one wasted call when a request grows; nothing for messages that are bot or small talk.
- **D, drawing the pages in parallel with verify: dropped after measuring.** Rendering the pages takes about 0.5 s per answer
  (median of 6 recent answers); the 4-5 s "post" stage is almost all Telegram upload and send, so the gain would be under a second.

## Expected effect (an estimate from the measured stages, to be checked)
The triage and the photo download leave the critical path and the loop no longer oversleeps: about 10-15 s of the 46 s pre-triage
stage, so the median should move from about 99 s to about 85 s on the CLI (about 62 s on the API). Not reachable by this decision:
the 30 s settle itself, and solve + verify (about 40 s on the CLI).

## Not done (needs its own decision)
- C: start the solve while the sender is still settling and restart it when a message follows (estimated another -25 s; complex, tokens).
- Reacting at the first sight of a task (now after triage, i.e. when the job starts): possible on top of B, but a request that grows
  leaves a reaction on an older message, so it needs care.
- API for the latency-critical calls (about -25 s, about 6.6 USD/day), and a lower effort for easy problems (needs a quality measurement).

## Check after one day of live traffic
`python tools/latency_report.py --since "<restart time>"` against the baseline above; `counters` in the service log for
`pretriage_used` / `pretriage_done` (used should be most of done); any `pre-triage ... not done` log lines.
Revert: config `"pretriage": false` and `"exact_wake": false`, restart (no data format changed).
