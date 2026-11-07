# DECISION-001: verify measurement runs offline, never against the live service

Date: 2026-11-08
Status: accepted (owner chose Variant A)

## Question
How is the detection rate of the independent `verify` stage measured, given that the service is
live (`live = True`) and replies go out in the owner's name?

## Options considered
| Option | Summary | Trade-off |
|---|---|---|
| **A. Offline harness (chosen)** | A tool under `tools/` replays saved jobs, injects known errors, calls `llm.run` only. | Synthetic errors, not the live distribution. No risk to live replies. |
| B. Make `verify` blind in production now | Verifier never sees the reply; Python compares final answers. | Change without a measurement; live reply quality at risk. |
| C. Shadow mode in production | Blind verifier runs beside the real one and only logs. | Extra opus call per job; touches live code. |
| D. Do nothing | Keep the plan on paper. | The stated intention to measure stays unfulfilled. |

## Decision
A. The harness reads `~/.tg-solver` read-only, never imports the Telegram client, never writes to
`state.db`, and never sends anything. A production change to `verify` (B or C) is a later decision
that needs the harness result first.

## Why
- Ground truth does not exist in the saved data: 75 stored verdicts (71 correct, 3 incorrect,
  1 unsure) only mean "a second call agreed". Injected errors give a known answer key.
- Today `verify` is shown the proposed reply (`prompts/verify.md`, `service.process`), and both
  solve and verify run on `opus`. Whether that lets errors through is the open question.

## Affected components
- New: `tools/verify_eval.py`, `tests/test_verify_eval.py`, `prompts/verify_blind.md`.
- Untouched: `tgsolver/` (service, store, llm, prompts used in production).

## Known limits (must be repeated with any result)
- Errors are synthetic; the sample is small; one domain (maths tasks in Uzbek); one model family.
- Condition B changes both the input (no reply) and the comparator (code, not a model), so a
  difference between A and B has two causes.
- B cannot see intermediate steps by construction; it can only catch final-answer and statement
  errors.
