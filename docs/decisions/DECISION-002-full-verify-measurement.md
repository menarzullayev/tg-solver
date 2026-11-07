# DECISION-002: run the full verify measurement now, 12 controls + 12 per error kind, A and B

Date: 2026-11-08
Status: accepted (owner chose Variant A)
Follows: DECISION-001

## Question
How is the measurement run, given 50 eligible saved jobs and a measured cost of about $0.07 and
18 s per call?

## Options considered
| Option | Summary | Trade-off |
|---|---|---|
| **A. Full run now (chosen)** | 12 controls + 12 each of final / step / statement, conditions A and B on the same cases. 96 calls, about $7, about 30 minutes. | n = 12 per cell: wide intervals (about +-20-25 points). |
| B. Condition A only, 50 jobs x 3 kinds | About 150 calls, about $11. | No A-vs-B comparison. |
| C. Wait for more jobs | No cost now. | The essay's "no results yet" stays. |
| D. Improve B's comparator first | A model compares answers. | B stops being a simple code check. |

## Analysis rule (fixed BEFORE the run, so the result cannot choose its own test)
- Cases are paired: A and B see the same corrupted case.
- Primary comparison: kinds `final` and `statement` pooled (24 injected cases). `step` is reported
  for A only; B cannot see steps (labelled not measurable in the report).
- H1 (the owner's hypothesis): a verifier that sees the reply (A) misses more errors than a blind
  one (B). H1 is **supported** only if both hold: (detection B - detection A) >= 0.15 on the pooled
  cells, and the exact two-sided McNemar test on the discordant pairs gives p < 0.10.
- Anything else is reported as **not supported** (including "inconclusive"), never as "no
  difference".
- False alarms on controls are reported for both conditions and are not hidden behind detection.
- Failed calls are counted and reported; a cell with errors is flagged, not silently shrunk.

## Why
- The pilots validated the tool; they say nothing about the verifier (n = 2-3 per cell).
- 12 per cell is the most the data supports; waiting costs the essay its first real number.

## Affected components
- `tools/verify_eval.py` (paired report), `tests/test_verify_eval.py`.
- Untouched: `tgsolver/`. Output: `~/.tg-solver/eval-verify/` (outside the repository, private data).

## Limits (repeated with the result)
Synthetic errors; 12 per cell; one domain (numeric maths tasks in Uzbek); one model family; B
differs from A in input and in comparator; deletions of a number from the statement are not
measured; step errors are measured for A only.
