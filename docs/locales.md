# Locales (Fluent)

User-facing bot texts live in `locales/<lang>/<module>.ftl`, rendered by `tgsolver/shared/i18n.py`.

| File | Covers |
|---|---|
| `control.ftl` | owner commands in Saved Messages, including the HELP text |
| `service.ftl` | owner notices and the continued-list caption in the service |
| `stats.ftl` | the `.stat` report, its table and chart labels, draft-reason labels |

## Status

- **uz**: the source and the only language the bot answers in today. Parity tests
  (`tests/test_i18n_parity.py`, `tests/test_service_parity.py`, `tests/test_stats_parity.py`) hold each
  text to the wording it had before it moved to Fluent.
- **ru and en**: drafts written with the uz text as the source. They are not used by the bot yet. Each
  file starts with a line that says it is a draft.

## Review of the ru and en drafts (owner)

Before a draft becomes the text of a language, check:

1. The meaning matches the uz text, including the commands and the examples (`.live on`, `.stat bugun`).
2. Command words stay as the bot accepts them. Only the surrounding text is translated.
3. Numbers, names and placeholders (`{ $chat }`, `{ $count }`) are kept.
4. Tone and terms are the owner's choice; the drafts are a starting point.

When a draft is accepted, remove its "Draft" line from the file and add a test that uses that language.

## Adding a text

1. Add a key to the uz file, then the ru and en files (the Fluent key check fails on a missing key or a
   different set of variables).
2. Use `i18n.text("key", arg=value)` where the old string was. Arguments are passed as text.
3. Add a parity test that compares the new text with the old string, with the same arguments.
