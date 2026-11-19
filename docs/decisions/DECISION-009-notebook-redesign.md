# DECISION-009: notebook page redesign (sepia paper, open notebook, highlight system)

Status: DECIDED 2026-11-20 by the owner; the prototype in the tg-solver group was approved the same day. Implemented in `tgsolver/handwrite.py` (config `page_style: sepia`, `page_spread: true`; both default off in code), `prompts/format.md`, `recent.py`; tests `tests/test_handwrite_style.py`. The service must be restarted to pick the config up.

## Measurements (120 real replies, text only, A4 width, page height x1.46 = Telegram 2560 px limit)

| font scale | one page | open notebook (2 pages side by side) |
|---|---|---|
| 1.0 | 37 % | 78 % |
| 0.9 | 52 % | 87 % |
| 0.8 | 62 % | 93 % |
| 0.7 | 69 % | 100 % (longest = exactly 2.00 pages) |

No 100 % guarantee: Telegram downscales a photo to 2560 px on the long side, the sample is small, and 0.7x text needs zoom on a phone.

## Decisions

1. Paper: style 8 "eski qog'oz" (sepia). Layout: open notebook, 2 pages side by side in one image (about 2480x2543 px), font ladder 1.0 -> 0.6 until it fits.
2. Highlighted kinds: final answer, intermediate result, formula/theorem used, warning / common mistake.
3. Marking, colour = meaning:
   - answer: red hand-drawn frame + red star in the margin;
   - intermediate result `==text==`: green marker;
   - formula/theorem `++text++`: orange wavy underline;
   - warning `!!text!!`: blue text, blue "!" and a blue vertical bar in the margin.
4. Look: hand-drawn (jittered lines, uneven marker); no legend on the page.
5. Rule: the model tags; code caps it at 8 marks per open notebook; the answer is always framed. If the model tags nothing, code marks "Demak, ..." lines green and "Javob" red (fallback).

## Known traps found while prototyping

- `handwrite.inline_boxes(page, text, size, colour=INK)` binds INK at import, so headings ignore a changed `H.INK`; use `colour=None` and read the global at call time.
- Class constants (`H.Page`, `H.INK`, `H.RED`, `H.MARK`, `H.SIGNATURE_INK`) are read at run time and can be swapped per style; `H.MM` must follow the DPI.
- Prototype code (not in the repo): scratchpad `styles.py`, `proto2.py`, `proto_engine.py`.

## Implementation notes

- Pages: `render()` -> `render_spread()` tries `SPREAD_SCALES` with dry layouts (no PNG), then renders once; more than two pages at 0.6 -> several spreads at 0.7. A one-page answer stays one page.
- Statement -> grey tight quote (`quote_statement`); `<details>` are NOT dropped (pages-only groups get nothing else, so the calculations must stay).
- Cap: `MARKS_PER_SPREAD = 8` counted per tag (not per word) at draw time, so tags over the cap are plain text.
- `++`/`!!` are stricter than `==` (opening tag after a space, closing after a non-space) so `i++ and j++` and `Ajoyib!!` stay text. `recent.unmark` and `recent.plain` strip all three.
- Sanity run: 25 past replies in sepia + spread -> 25 single pictures, median 1.9 s, max 6.2 s, 0 formula fallbacks.

## Open

- Hand-drawn figures inside the notebook (next topic, 2026-11-20).
- Measure after a day live: how many replies carry model tags vs the fallback; deleted/disputed pages.

## Figures in the notebook (2026-11-20, owner)

Decisions: style A (graphite + coloured pencil, sketch mode); every task a picture explains gets one ("chizma mumkin bo'lgan hammasi"): chemistry mole chains and mass balances, physics forces and graphs, genetics and probability trees, sets (Venn), number lines, algorithms; the existing geometry/graph/flow figures are redrawn by hand; placement = where the model puts `{{figure n}}`, next to the step; one model call, the existing verifier checks the drawing, a bad one is dropped silently (the answer goes out without it).

Implementation (same day): `figure.render_hand()` = `render()` with matplotlib `path.sketch`, transparent picture (`labels.PAPER = "none"`), recolour to the pencil palette (`figure.HAND_INK`); site plans stay exact. `tgsolver/scheme.py`: kinds `chain`, `tree`, `sets`, `numline` (data only, validated, limits on counts and text length). `Service._draw` also writes `<name>_hand.png`; `Service.page_figures` gives the pages the pencil version, the rich message keeps the clean one. Prompts: `figure.md` (scope + scheme fields), `verify.md` (schemes are checked against the solution).
Live check: the larger SOLVE_SCHEMA (packed figures, 8.2k) compiled on the Messages API (haiku, 10 s).
Not measured yet: how often the model draws a scheme, and how often the verifier rejects one; look at it after a day live.
