# DECISION-010: headers and footers of the answers (2026-11-20, owner)

## State before (measured from code and stored replies)
- Page picture: date top right, `n/N` below it, title from page 2; signature "[Telegram] @menarzullayev" bottom right; the closing AI-note quote at the end of the text.
- Pages-only groups (10): album as a reply to the task, caption = bold title, `Javob: ...`, (5 `links_ok` groups) recent-solutions block + `#yechimlar`, AI note. The note was therefore on the page AND in the caption.
- Rich group (`oliy_matematika_tv`), DMs, drafts: slideshow of pages, `# title`, `**Javob:**`, collapsed full text, collapsed recent block, warnings and AI note as quotes.

## Decided
1. Header: the date is gone (`page_date`, default false); `n/N` and the title from page 2 stay.
2. Footer of a hand-drawn page: the long closing quote is replaced by one short line beside the signature, in the language of the answer (`disclosure.FOOTER_NOTES`): "AI (Claude) yordamida tayyorlandi · xato topsangiz, javob ostida yozing · @menarzullayev"; the font shrinks until the line fits the page. Rich messages and captions keep the full note (and its "mustaqil tekshiruv" wording). Plain (grid) pages keep the quote.
3. Caption of pages-only groups: a closing line inviting a reaction (`disclosure.REACTION_ASK`: "Foydali bo'lsa, 👍 bosing", Cyrillic and Russian forms); config `reaction_ask` (default true); only added together with the AI note.

## Still open (second round)
- Rich group structure, the draft card in Saved, the place of "Taxmin." and the warnings (top of the page instead of the bottom).

## Notes
- Tests: `FooterTest` in `tests/test_handwrite_style.py`; conftest resets the handwrite flags after every test (Service() sets them).
- Pitfall seen while writing this: in this environment `\n` inside a Bash heredoc reaches Python as a real newline; use `chr(92)` or the Write tool when a file must contain a backslash escape.
