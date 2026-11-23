# DECISION-015: neutral wording for replies to "your answer is wrong" (2026-11-23, owner)

## Measured (jobs/*.json, 2026-10-11 .. 11-23; ~/.tg-solver/analysis-20261123/)
- 25 jobs flagged `disputed` by the solver; 17 posted: 14 "Oldingi javob to'g'ri" (defence), 3 "Tuzatish" (the earlier answer was wrong; all three were right to admit), 2 other.
  3 were asked, 3 drafted. `max_rechecks` (3) never fired: longest thread had 2 earlier answers.
- Defence texts sometimes guess the member's mistake ("ehtimol ab=29 tashlab yuborilmagan", "sizda ... xato ketgan") or the book ("agar kitob javobi boshqacha bo'lsa ...").
- Member reaction (9 read): one "Thank you" and one "Rahmat", one continued dispute ("Endi 3-qatorda xato"), the rest silent.

## Decided (owner)
1. Wording: ONE neutral opening line, "Qayta tekshirildi: natija o'zgarmadi." or "Tuzatildi: <where> ...", then the solution with the disputed step shown clearly.
   No guessing of the member's mistake, no book/options/misprint remarks, no "oldingi javob to'g'ri/noto'g'ri" verdict.
2. Delivery unchanged: every re-checked answer goes to the group by itself.
3. Cap unchanged: `max_rechecks` stays 3.

## Implemented
- prompts/solve.md, section "Answers already posted to the same material": the opening-line rule above. No code change.

## Not verified
Prompt-only change; whether the real model follows it must be read off the next dispute answers (jobs with `solved.disputed`).
