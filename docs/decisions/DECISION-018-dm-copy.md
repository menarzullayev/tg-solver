# DECISION-018: the group answer also goes to the asker's private chat (2026-11-24)

## Request
After an answer is posted in a group, send the same answer to the private chat of the person who posted the task, as a
Quote&Reply, to both places; measure the people's reaction to this structure later.

## What the history said (879 group answers, 271 askers, `state.db`)
About 36 answers and about 18 distinct askers a day (peak 56 / 27); 68 % of the askers asked more than once; 49 % show an
@username; 2 % of our group answers were deleted later. The account is the owner's personal Premium account: Telegram can
restrict an account that writes to many people who never wrote to it (it has already reacted to this account with a 23.5 h
FloodWait after about 14 invites and with growing username-lookup waits), and a few groups removed the account after "are you an AI?".

## Decisions (owner)
1. **Rollout:** everybody from the start, no control group (the A/B option with half of the askers was offered and not taken).
2. **Safety:** automatic pause of the copies for 24 h with an alert in Saved Messages when Telegram answers with PEER_FLOOD /
   FloodWait or when 5 of the last 10 attempts are refused or fail; a person who writes "stop" (and similar short phrases in Uzbek,
   Russian, English) in the private chat is never written to again. NOT taken: a daily cap, a gap between sends as a rule, a night
   quiet period, an intro line. (Technically, copies still go out one at a time with 3 s between them; that is not a cap.)
3. **Look:** the same rich message as in the group (text + notebook pages), as a reply to the person's own group message (Telegram
   shows it as a quote of that message), no intro, no "stop" hint.
4. **Which answers:** every normally posted answer, answers with a warning, and dispute re-checks. NOT: confirmations of someone
   else's solution, drafts, questions, owner commands (`.solve`, `.fix`), private-chat answers.
5. **Measuring:** record delivery status and errors (done); read marks and reactions on the DM (NOT built yet, see below); the
   person's replies and the re-ask rate (replies are visible through the existing private-chat reader; "stop" is recorded).
6. **Test first** on the owner's second account, then switch on for people.

## Design (code)
- `tgsolver/dmcopy.py`, hook after the group answer in `Service.process` (`dm_copy.queue(...)`), config `dm_copy` (default **false**).
- Recipient = the author of the message our group reply answers (the requester's own message). A third person whose photo the
  requester pointed at gets nothing.
- Delivery runs on its own single worker thread after the group message is out and never changes the group outcome. A copy that
  ends in a timeout is never sent again (it may have arrived); refusals (privacy, blocked, unreachable) are remembered and not retried.
- Tables `dm_out` (one row per attempt: group, task message, asker, answer ids, DM ids, status, error) and `dm_optout`.
- The userbot server's `send_rich_message` got a `reply_chat_id` argument (commit 7ff783e in telegram-userbot-mcp-pro): a reply to a
  message of another chat. A hand-written quote text is rejected by Telegram (QUOTE_TEXT_INVALID); the plain cross-chat reply works
  and Telegram attaches the original message as the quote (verified 2026-11-24 with a rich message to the owner's second account).

## Verified
Unit tests (tests/test_dmcopy.py, 45 incl. the private-chat reader tests; server tests/test_rich_cross_chat.py, 4); the full suite
(1597) and the server suite (202) pass. Live check: see "Live check" below.

## Risks the owner accepted or should watch
- Telegram can limit the account for unsolicited private messages; the automatic pause only reacts after the first signal.
  Without a control group the effect of the copies cannot be separated from other changes.
- People are told nothing about why they get a private message and are not told how to stop (no intro). They can still block,
  which is recorded as an opt-out.
- A contact of the owner who writes "stop" cannot be heard: the private-chat reader skips contacts.

## Not built yet (decision 5, second half)
Read marks and reactions on the DM messages need a periodic collector; its data format can only be learned from a real delivery
(done after the first real copies), together with a report.

## Switch on / off
`config.json`: `"dm_copy": true` (restart: `.\stop.ps1`, `schtasks /run /tn tg-solver`). Off: `false`. Pause file:
`~/.tg-solver/dm_pause.json` (delete it to resume after an automatic pause). Opt-outs: table `dm_optout`.

## Live check
2026-11-24 05:1x, dry run on the owner's second account (@NarzullayevS), through the real send path (`Service.send_answer` with
`reply_chat`), using the stored answer 2650330 of icc_kimyo_guruh, after the userbot server was restarted with `reply_chat_id`
(restarted by tg-solver, not elevated): sent in 3.4 s; the receiving account saw a rich message with a notebook-page photo,
a heading, the answer, the collapsed full text and the AI quote, with `reply_to_message_id` = 2650330 and an `ExternalReplyInfo`
(the cross-chat reply). Same structure as the group message. NOT yet tested with a stranger and with a real photo task.
State after the dry run: `dm_copy` is still false in config.json (nothing goes to people); the running service (started 04:43)
has no DM code yet and needs a restart when the copies are switched on.

## Switched on
2026-11-24 05:21 (owner's yes after the dry run): `"dm_copy": true` in config.json, service restarted (pid 49016) with DM copies,
look ahead (DECISION-017) and `claude -p` (DECISION-016). First real copies appear in the table `dm_out` with the next answers.
