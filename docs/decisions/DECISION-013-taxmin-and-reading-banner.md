# DECISION-013: no Taxmin line, no generic "could not read" banner (2026-11-23, owner)

## Measured (state.db + jobs, 2026-10-11 .. 11-23; ~/.tg-solver/analysis-20261123/)
- 13 assume-and-state answers (all since 18 Nov; mean confidence 0.60 against 0.89 for ordinary answers). In 8 of 13 the system
  guessed the problem itself: a cut-off question ("savol rasmda yozilmagan, variantlarga qarab ... deb oldim"), a "sample" problem for a
  request without a concrete problem ("Javoblari xatomi", "7 D bo'lmaydimi", "kim differensial tenglama biladi"). 2 stacked several
  guesses on one handwritten sketch (mm values, an angle), 3 picked one problem out of several.
- Member reaction to the 13: one "rahmat", one "menga yechim kerak emas", one "this was not the question", ten silent.
- The generic banner "Rasmdagi shartni to'liq aniq o'qib bo'lmadi" (12 answers) says nothing about what is uncertain; members answered
  "K nimaligini tushinmadim", "Torimi bu".

## Decided (owner)
1. The question itself is not visible but other parts are: solve only the problems that are fully visible (condition AND question); if none is, stay silent.
2. One value or word of a fully visible problem is ambiguous: solve under the chosen reading, state it in the **Shart.** section; no separate `**Taxmin.**` line.
3. No concrete problem in the message: the assume-and-state path stays closed (with DECISION-012 triage sends such messages to "none").
4. The generic reading banner is gone. Only one specific sentence naming what was read as what ("Rasmda 7 yoki 1 ko'rinadi: 7 olindi.") may be shown, and
   nothing when the solver gave none.

## Implemented
- SOLVE_SCHEMA `reading_note` (optional string). `disclosure.with_warnings(..., kind "reading")` appends `> ⚠️ <reading_note>` only when given; the fixed
  reading text in WARNINGS is no longer used. calc/chem warnings are unchanged.
- ASSUME_DIRECTIVE and prompts/solve.md ("Unclear task: assume and state", new "Partly visible photos" section, `reading_note` field).
- The `**Taxmin.**` first-line requirement and its gate ("taxmin qatori yo'qolgan") are removed; an assumed result is used when status is "solved" and the
  message is not empty; ASSUMED_NOTE tells the checker the reading sits in the Shart section.
- handwrite.py still renders a legacy `**Taxmin.**` line if one appears (old messages, tests); nothing produces it any more.

## Not verified
The prompt changes are covered by wiring tests only; whether the real model follows them (no guessed questions, a specific `reading_note`) must be read off the
first live answers (see jobs/*.json, `solved.reading_changed` and the reply text).

## Tests
tests/test_assume_and_state.py (reading note shown, no generic banner, need_clarification result not posted), tests/test_guards.py (changed reading shows the
note, none without it, cosmetic difference without banner), tests/test_disclosure.py. Full suite 1531 passed (test_handwrite_delivery's old JPEG failure deselected).
