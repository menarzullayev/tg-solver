# tg-solver

Watches Telegram groups and replies to posted tasks (maths problems, exercises, questions,
photos of them) with a checked solution, formatted to read well on a phone.

## How it works

```
listener (Python, every 15 s)          no LLM, reads the group through the shared
        |                              telegram-chigwell MCP server (no new session)
        v
batch per sender, 45 s of quiet        "hello" + photo + caption become one request
        |
        v
triage   claude -p, haiku              task / posted solution to check / none (ignored)
solve    claude -p, opus               reads the photos, writes the reply
                                       (a posted solution that is right gets no reply)
lint     Python                        phone-width rules; one reformat pass if needed
figure   Python, matplotlib            geometry tasks: draws the figure from the model's
                                       coordinates (a declarative spec, never code)
verify   claude -p, opus               independent re-solve, compares every number
        |
        +-- verified and fits a phone  -> reply in the group
        +-- anything else              -> draft in Saved Messages with the reason
```

The model runs with `--tools ""` and no MCP servers: it can only return JSON. It cannot
read files or send messages, so text planted in a group message cannot make it act.
Sending is done by the Python service alone.

## Run

```
.\run.ps1                 start hidden in the background
.\stop.ps1                stop
.\install-autostart.ps1   start at logon (Task Scheduler task "tg-solver")
python -m tgsolver.service --once
python -m tgsolver.service --replay oliy_matematika_tv 2745521 2745522
uv run pytest
```

## Environment variables and deploy

Every variable is optional; unset means the old behaviour.

| Variable | Meaning |
|---|---|
| `DATABASE_URL` | State database as a URL (`postgresql+asyncpg://…`, `mysql+asyncmy://…`, `sqlite:///path`). Unset: `state.db` in the data folder. Database tests run only when it names PostgreSQL or MySQL. |
| `TGS_PROBE_PORT` | Loopback probes on 127.0.0.1: `/health` (process up), `/ready` (the state database answers within 2 s and `get_me` returned the account in the last 5 minutes), `/metrics`. A busy port is logged and the service runs without probes |
| `HC_PING_KEY` | Healthchecks.io project ping key. The check `tg-solver-service` gets `/start` at startup, then every minute a ping while ready or `/fail` when not |
| `SENTRY_DSN` | Sentry error reporting |
| `TGS_SECRETS_FILE` | sops-encrypted JSON file (see `.sops.yaml`); its keys fill variables that are not already set |

The schema is managed by Alembic (`alembic.ini`, `migrations/`): `DATABASE_URL=… uv run alembic upgrade head`.
The deploy procedure for the production SQLite file is in `docs/deploy/RUNBOOK.md`.

Bot texts are in `locales/<lang>/*.ftl` (Fluent); see `docs/locales.md` for the review status of
the ru and en drafts.

`--replay` runs the full pipeline on existing messages and always sends the result to Saved
Messages, never to the group. Use it to test prompt or format changes.

On first start the service records the current history as context and answers only messages
that arrive afterwards. Messages older than `max_age_minutes` are not answered live.

Tasks skipped that way that nobody answered can be solved later (DECISION-021): `python -m tgsolver.backlog`
writes the queue of the last 7 days, the running service works it off one at a time behind the live requests,
and `python -m tgsolver.backlog --report` shows what became of each.

## Solving an old message on command

Reply to any message in a watched group, from the owner's account, with

    .solve [optional instruction]

and that message is solved and answered in the group, however old it is and whether or not
someone already answered it. The instruction is passed to the solver ("only problem 35",
"by Cramer's rule", "short"). Messages the same person sent within three minutes of the
target (a greeting, more photos) are taken along. Only the account in `my_user_id` can give
the command; `.solve` written by anyone else is an ordinary message. Verification and
`min_confidence` still apply: an answer that fails them goes to Saved Messages.

The command message itself is deleted from the group as soon as the service picks it up
(`delete_command` in `config.json`; default on). It is the only thing the service deletes.

## Control from Telegram

Only the owner's account (`my_user_id`) can give commands; an unknown `.word` is ignored.

Written in Saved Messages; the service answers there:

| Command | Effect |
|---|---|
| `.status` | state, mode, groups, today's counts, confidence threshold |
| `.pause` / `.resume` | stop answering (messages are still recorded) / continue |
| `.live on\|off [group]` | post to the group, or drafts only; globally or for one group |
| `.list`, `.add group`, `.del group` | watched groups; a new group is live at once and its history is never answered |
| `.conf [0..1]` | show or set the confidence threshold |
| `.stats [days]` | counts, draft reasons, average answer time, most active askers |
| `.block @user` / `.unblock @user` | never answer this person automatically |
| `.send [remark]` | as a reply to a draft: post it in the group; with a remark it is corrected and checked again |
| `.help` | this list |

Written in the group as a reply; the command message is deleted when picked up:

| Command | Effect |
|---|---|
| `.solve [instruction]` | solve the replied-to message (see above) |
| `.fix remark` | as a reply to the service's answer: solve again with the remark, post a new answer |
| `.undo` | as a reply to the service's answer: delete that answer |

`.fix`, `.undo` and `.send` work only on messages the service itself posted (table `sent`).
These settings live in `~/.tg-solver/runtime.json`; `config.json` only seeds them once.

## Configuration (`config.json`)

| Key | Meaning |
|---|---|
| `chats` | Groups to watch on the very first start only. After that the list lives in `~/.tg-solver/runtime.json` and is changed with `.add` / `.del`; this key is left empty so it cannot drift from the real list |
| `live` | `true`: verified answers go to the group. `false`: everything goes to Saved Messages |
| `mcp_server`, `my_user_id` | Telegram account used (must have Premium for rich formatting) |
| `settle_seconds` | Quiet time after a sender's last message before the batch is processed |
| `keep_pages_hours`, `keep_media_hours` | How long rendered notebook pages and the photo cache stay on disk (24 h); older files are deleted hourly |
| `reactions` | A task in a live group gets a reaction while it is solved (👀, ✍, 🤔 or 👍, the first the group allows) and 👍 (or 👌, 💯, 🔥) once the answer is posted; any other ending takes it off. Needs the fork's `get_available_reactions` tool |
| `reactions_off` | Chats that get no reaction. The members' right to react is also read from each group once a day; this list overrides it |
| `send_gap_seconds` | Seconds between two messages to a group. A group not listed gets its slow mode (read once a day) plus 5 s |
| `dm_group_context_hours` | A question in a private chat also sees the same person's task answered in a group in the last N hours (24): the answer text and the task photo go into the prompts, and a new answer must not contradict it |
| `events`, `full_sweep_seconds` | Read only the chats that had a new message (`wait_for_events` of the newer telegram-mcp); every chat is still read on start, after a server restart or event gap, after an error and every `full_sweep_seconds`. Without event tools on the server the service polls every chat every `poll_seconds` |
| `models`, `timeouts` | Model alias and time limit per stage |
| `handwrite` | Put handwritten notebook pages at the top of each answer |
| `mirror`, `mirror_seconds` | Private chats whose media is copied to Saved Messages (see below) |
| `mirror_events`, `mirror_full_seconds` | The mirror reads a chat only when the event log shows a new message in it (default on); every chat is still read on start, after a restart, gap or error, while a copy waits for a retry and every `mirror_full_seconds` (600) |

## Handwritten pages

With `"handwrite": true` every answer is also drawn as pages of a squared school notebook
(`tgsolver/modules/drawing/infrastructure/handwrite.py`), and the pages open the rich message itself, before the text
(decision of 2026-11-04). A rich message holds at most 10 pictures, drawings included; pages
that do not fit follow as an album replying to the answer, and if the message with pages
fails, the answer is sent again without them. The font is Patrick Hand
(`assets/fonts`, SIL Open Font License), chosen out of ten drawn on the same page. Formulas
are drawn by matplotlib's mathtext; matrices are laid out cell by cell, and TeX that mathtext
does not know is rewritten first. Drafts in Saved Messages get the pages too. A drawing or sending error never blocks the answer.

## Media mirror

Every photo, file, voice or video (not stickers) a watched user sends in a private chat is downloaded and sent
again (not forwarded) to the Saved Messages of the account that received it, with a caption such
as `📎 Sevinch · 01.11 21:40 · shaxsiy chat · fayl: plan.dwg` and the user's own text. Each
`mirror` entry is `{"server", "chat", "user_id", "label"}`; one entry per account. It runs in its
own thread, so a long solve never delays a copy. History from before the start is not copied; a
failed copy is retried up to 3 times. Copies stay in `~/.tg-solver/mirror/<server>/<chat>_<id>/`.

## Data (`~/.tg-solver`)

`run.json`, `stop.request`, `crash.log` (how the last run ended: a start after a kill or crash logs
`previous run pid=N ... ended without stopping`, after `stop.ps1` `was stopped by stop.ps1`; a normal
exit or a signal logs `stopping: <reason>`; `tgsolver/lifecycle.py`),
`state.db` (messages and jobs), `service.log`, `jobs/<chat>_<id>.json` (full trace of each
request: triage, reading of the task, verdict, message), `media/` (downloaded photos; they
must live under the home folder, the only root the Telegram server may write to).

## Figures

For geometry tasks the solver also returns a figure spec: named points with exact
coordinates, segments and vectors (arrows), circles, lateral surfaces (cylinder, cone), angle
marks, shaded faces
(`prompts/figure.md`). For tasks about functions it returns a graph instead: formulas in `x`,
parametric and polar curves in `t`,
marked points, asymptote lines, shaded areas (under a curve or between two curves); with no
formula but an x-range it draws bare axes for vectors and points given by coordinates. Formulas are parsed with `ast` against a
whitelist in `tgsolver/modules/drawing/infrastructure/graph.py`; nothing the model writes is ever evaluated as code. `tgsolver/modules/drawing/infrastructure/figure.py`
validates it and draws a PNG that is embedded in the reply (one drawing per problem, up to four,
each where the solver puts its `{{figure N}}` line; limit points and holes are open circles): drawing and solution are one rich
message (the solver marks the place with a `{{figure}}` line). This uses `send_rich_message`,
a local addition to the Telegram MCP server (`~/tools/telegram-mcp-chigwell/LOCAL_PATCHES.md`). For solid geometry the view
is fitted to where the same labelled points sit in the task's own picture, so the drawing
looks like the book's; otherwise a view is picked in which no points or edges overlap. The
verifier sees the drawing and can reject it; the answer is then posted without it.

Construction flows (sections × processes with rhythms, `tgsolver/flow.py`): the model gives
only the section order, the rhythms and the crew sizes; the program computes the schedule
with continuous crews and draws the calendar chart of every process with the workers-per-day
chart under it (`N max`, man-days).

An answer is posted to the group only if the verifier agrees, the format fits a phone, and
the solver's own confidence is at least `min_confidence`. Otherwise it becomes a draft.

Needs `uv sync --frozen` (Python 3.14); without uv, `uv export --frozen --no-dev` gives a requirements file.

## Phone format

The rules live in `prompts/format.md` and are enforced by `tgsolver/lint.py`.
Supporting material (checks, routine arithmetic) may go into collapsible `<details>` sections;
the lint keeps them well formed, at most four, and never around a heading or the answer.
Every reply opens with a `**Shart.**` section that states the task in full, typeset, so a
misread number can be spotted against the photo (`lint_reply` refuses a reply without it).
Tables are allowed only as `<table bordered compact>` (Markdown tables are not compact and
scroll on phones): one row per line, at most 6 columns, 10 rows and 26 characters per row.
`tests/approved_mobile.md` is a message confirmed to read well on a phone;
`tests/rejected_wide.md` is the one that needed horizontal scrolling.

## Measuring the verifier (offline)

`tools/verify_eval.py` measures how often the `verify` stage catches a known error, with and
without being shown the proposed reply. It reads `~/.tg-solver` read-only, calls `llm.run` only,
and never touches Telegram or `state.db` (decision: `docs/decisions/DECISION-001-verify-measurement-boundary.md`).

```
python -m tools.verify_eval plan   --n-inject 36 --n-control 12 --seed 1
python -m tools.verify_eval run    --condition both [--limit N]
python -m tools.verify_eval report
```

Only saved jobs with a short numeric final answer, no drawings and no earlier answers are used;
proofs and how-to questions are left out. Results land in `~/.tg-solver/eval-verify/`.
