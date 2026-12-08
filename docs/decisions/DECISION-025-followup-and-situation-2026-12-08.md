# DECISION-025: questions under our answers, and the situation drawing for every task (owner, 2026-12-08)

Evidence: the two answers of the morning of 2026-12-08 (IDC_chat 166493, 5.76-5.78; kimyodan_masalalar_guruh 2645719,
problem 41). Both results were right. Both answers showed only chains of computing steps. At 11:59 a member replied
to our answer 2645720 with "1:1 degani uchun x:x oldizmi?". Triage called that chatter, so no one answered.

| # | Topic | Decision | CTO advice | Accepted |
|---|---|---|---|---|
| 1 | A question about one step of our answer, asked as a reply to it | a short explanation: the statement, 2-4 lines on that step with the numbers of the answer, the result; no drawing, no full solution again | same | yes |
| 2 | DECISION-023 item 4 (the first drawing shows the situation) did not hold in algebra and chemistry | it stays for every task: chemistry gets flasks, the model is made to draw the situation | only physics and geometry | no (owner chose "for all") |

Implementation:
- Item 1: triage.md treats such a reply as a "task". solve.md writes only the explanation. verify.md accepts a
  reply that explains one step. figure.md leaves `figures` empty for it. A question showing the answer is wrong is
  still a dispute (DECISION-015).
- Item 2: there is a new scheme kind "vessels". It draws flasks in a row: the contents and amount of each, what is
  added on the arrow, a gas that leaves as an arrow up. figure.md names it as the first drawing of a chemistry task.
  When every drawing of a solved reply is a "chain", one more call ("situation", the solve model) asks for each
  problem's situation drawing. That drawing goes before the problem's chain and the `{{figure N}}` marks are
  renumbered. If the call fails, returns a chain again, or 6 drawings are already there, the chains go out as before
  (counter `situation_failed`). Counters: `figures_chain_only`, `situation_added`, `situation_failed`.
- The old warning in `_draw` also fired when one redrawn chain was drawn on its own: IDC_chat 166493 had a graph and
  still got the warning. It now runs once, on the drawings as solved.

Cost: the situation call happens only when every drawing is a chain. It is one call to the solve model at the size
of a redraw, about $0.03-0.07. An explanation reply is one short solve and one verify.
