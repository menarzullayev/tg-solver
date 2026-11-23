# DECISION-014: one short AI line everywhere, no thumbs-up ask (2026-11-23, owner)

## Measured (state.db + Telegram reactions, 2026-10-11 .. 11-23; ~/.tg-solver/analysis-20261123/)
- Member replies to our answers that ask "which app / ChatGPT / AI": 5 of 144 answers before the note (3.5 %), 13 of 649 with the note (2.0 %), 1 of 92 with note
  and ask (1.1 %). Small numbers; "qaysi ilova bu" still comes with the note, the one-line page footer is easy to miss.
- 👍 ask ("Foydali bo'lsa, 👍 bosing", live since 20 Nov 22:00): TVfizika_group 16 of 79 answers had a reaction before the ask (20 %), 0 of 18 with it;
  kimyodan_masalalar_guruh 6 of 80 (8 %) before, 1 of 10 (10 %) with it. No lift visible, samples tiny, two groups only. Reactions also come unasked (👍 ❤ 🔥 👏).

## Decided (owner)
1. The AI note is ONE short line everywhere (pages, album captions, rich messages): "AI (Claude) yordamida tayyorlandi · xato topsangiz, javob ostida yozing"
   (Cyrillic and Russian forms). The long closing quote with "sun'iy intellekt ... mustaqil tekshiruvdan o'tkazildi ... qayta tekshiriladi" is gone, so the
   "independent check" claim no longer appears.
2. The 👍 ask is removed (`reaction_ask` default false; the mechanism stays, switch on with `"reaction_ask": true`).
3. Measuring success (reactions, member replies): by hand when asked; no automatic collection.

## Implemented
- disclosure.NOTES = FOOTER_NOTES = the short lines. Everything that finds the note by text (split_note, with_note, short_answer, block order) keeps working.
- service.py: `reaction_ask` default False (two places).
- Old messages in the groups keep the long note; only new answers change.

## Tests
tests/test_disclosure.py (wording, default without the ask, ask still works when on), test_pages_only.py / test_recent.py (ask switched on), test_handwrite_style.py
(note in the footer, language taken from the whole text). Full suite 1532 passed (test_handwrite_delivery's old JPEG failure deselected).
