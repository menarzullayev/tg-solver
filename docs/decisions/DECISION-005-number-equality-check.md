# DECISION-005: re-compute the number equalities of every reply

Date: 2026-11-10
Status: accepted (owner chose code checks before new subjects go live)

## Question
The owner added biology, informatics and English grammar as subjects, live from the start, and asked
for code checks first. Which check can a program make for certain, across subjects, without stopping
right answers (the chemistry check stopped four right answers out of four, DECISION-004)?

## Decision
- `tgsolver/arith.py`: in every `$$...$$` and `$...$` formula, two neighbouring sides of an equality
  chain that are made of numbers only (decimals with a comma, `\frac`, `\sqrt`, powers, `\cdot`, a single
  `:` as division, `%`, π, numbers in base 2/8/16 such as `1011_2`) are evaluated and must agree within
  the precision the reply shows. Anything else is skipped.
- `tgsolver/bio.py`: Chargaff's rule in a paragraph about double-stranded DNA (A = T, G = C, four shares
  add up to 100%); one strand and RNA are left alone.
- A failure adds the "calc" warning to the posted answer, like the chemistry check; every other gate
  still drafts. English grammar has no check a program can make; it relies on the checker model.

## Measurement before switching on (rule: no gate without it)
| Measure | Result |
|---|---|
| Past answers and drafts checked | 294 (1 847 number equalities read) |
| Answers flagged, final rules | **0** (13 with the first draft: every one a false alarm, each now a rule) |
| Real equalities with one digit changed (200 sampled of 1 620) | **195 caught (98%)** |
| Misses | a change in the 4th decimal of a rounded input, a `%` read as a label, one division by zero |
| DNA answers in the history | 1 (no flag); Chargaff is covered by hand-made cases only |

False alarms of the first draft and the rule each became: a block that continues the previous one
(starts with `+` or `-\,`); `%` on one side only (label or conversion, either reading may hold);
different units on the two sides; a lone `0=2` (a contradiction); a `*` operation the task defines and
coordinate pairs `(0,2)`; a rounded exponent (`10^{60{,}206}`); rounded inputs widen the tolerance only
when they have at least two decimals and four significant digits.

## Limits
Only plain-number equalities are read (most steps with a variable are not). One DNA answer in the
history. The tolerance trusts the precision the reply writes.
