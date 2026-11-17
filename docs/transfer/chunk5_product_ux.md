# Chunk 5: product / UX logic of Oliy Matematika TV (A) vs tg-solver (B)

Scope: everything in A that is not the model pipeline. Read-only analysis; no code was changed.
Paths: A = `D:\Linux\Projects\oliy-matematika-tv\app` (cited as `A:`), decisions doc = `A:..\docs\qa\AI_DECISIONS_2026-11-14.md` (cited `DEC:`), B = `D:\Linux\Projects\tg-solver` (cited `B:`).
B numbers used (only these, from `B:docs/STATS_2026-11-17.md`): 471 replies, 122 drafts, 34 questions, 17 replies later deleted (2.5%), 40 draft_need_clarification, 23 draft_cannot_solve, median reply latency 108 s.
Evidence labels: FACT = read in code/doc; INFERENCE = my reasoning; UNVERIFIED = not checked in code or on the platform.

Key framing: A is a BOT in a PRIVATE chat with one student; its replies carry the bot's name and a wrong answer costs one student. B is the OWNER'S personal account answering in PUBLIC groups; every reply is the owner's reputation, and 63 of its drafts (40 + 23) currently wait for the owner. Many A behaviours are cheap for A because of that difference and expensive for B.

---

## 1. A's user-facing behaviours and the rule behind each

### 1.1 Short answer first, "Batafsil" expands
- FACT: the standard reply is the "short" style with 9 rules (method in one sentence with reason, every step = formula + 3-8 word reason, no number "from nowhere", 2-3/4-5/max 8 steps, one check line, drop alternatives, keep `## Javob`): `A:ai-worker/aisolver/product.py:55-68`. Decision 2: "9 qoidali ixcham javob standart", measured by a judge (unexplained values 2.09 vs 2.64, clarity 4.27 vs 4.03, same price): `DEC:7`.
- FACT: a "📚 Batafsil" button sits under every short solution (`A:api/src/ai/ai-solve.service.ts:443` builds `bfKeyboard`, `A:api/src/ai/ai-batafsil.ts:36`). Pressing it sends a NEW message with the expansion, uses NO quota and creates no job; its cost is added to the original job (`ai-batafsil.ts:2-5`, test `A:api/test/ai-batafsil.test.mjs:120`).
- FACT, guard rails (`ai-batafsil.ts:9-16, 66-77`): button valid 24 h (`BF_TTL_MS`), max 2 tries per job, 10 per user per day, 1 running per user, 2 globally, decision order eligibility -> stale -> idempotency -> tries -> user limits -> global load. Double-click runs once (test `ai-batafsil.test.mjs:144`).
- FACT, quality guard: expansion shorter than 400 chars or an error -> one retry -> fresh full-style solve from the statement (`product.py:109-134`; decision 3, `DEC:8`: 2 of 10 expansions came out empty in the eval).
- Rule behind it: first answer must be fast and cheap to read; depth is opt-in and must not burn the free quota.

### 1.2 Assume-and-state instead of asking
- FACT: `PRODUCT_NOTE` in `product.py:28-48`: when something is unclear but a most-likely reading exists (cut-off option list, missing unit, ambiguous symbol) SOLVE under that reading, put one line `**Taxmin.** <reading used>` before `**Shart.**`, and add a closing line on what changes under the other reading. It never permits changing a clearly written number/sign. `need_clarification` ONLY when the statement is absent/unreadable, then ONE short question.
- FACT: when the pipeline does return clarification/cannot_solve, the reply is just the model's note and the user's attempt is refunded (`A:api/src/ai/ai-solve.service.ts:464-468`).
- Rule: "A student wants an answer, not a questionnaire."

### 1.3 Language/script detection and enforcement
- FACT, detection: `detectReplyLang` (`A:api/src/ai/ai-lang.ts:58-72`) scores Latin vs Cyrillic letters per message, ignores math tokens (`sin`, `dx`, ... `ai-lang.ts:15-18`), returns null on no evidence (digits/formulas only, tie) so the caller waits for a message that says something; Cyrillic is split into Uzbek (letters ў қ ғ ҳ weight 3, Uzbek word list) vs Russian (ы щ ь, Russian word list).
- FACT, storage: detected once from the first message with evidence, stored on `User.replyLang`; fallback order stored -> Telegram `language_code` "ru" -> Uzbek Latin (`A:api/src/ai/ai-preflight.ts:38-46`, `ai-lang.ts:75-79`). `/til` shows 3 buttons to change it (`A:packages/bot-core/src/index.ts:238-244, 451-458`; handler `ai-solve.service.ts:725-733`). English text is treated as Uzbek Latin (`ai-lang.ts:55-56`).
- FACT, enforcement: the script directive goes in the USER turn (cache-friendly) (`product.py:195-198`); after solving, `lint_language` (`A:ai-worker/aisolver/router.py:124`) checks the message and one cheap "rewrite ONLY the language and script, never touch maths" pass runs if it fails (`product.py:211-224`).
- Rule: answer in the person's script; never let the model drift to another alphabet; fix by rewrite, not by re-solve.

### 1.4 Non-task replies without quota (chat / unclear / off_topic)
- FACT: 6 intents `solve|explain|create|chat|unclear|off_topic` (`A:api/src/ai/ai-router.ts:8-10`). Haiku classifier is pluggable; a deterministic heuristic is the fallback on no classifier/timeout/garbage/low confidence (`ai-router.ts:144-161`). Rules: any real formula (`strongMath`) is never lost to a non-task verdict (`ai-router.ts:158-159`); photos are always `solve` (`ai-router.ts:106`); heuristic leans toward solving when math evidence exists (`ai-router.ts:101-125`).
- FACT: non-task gets a canned friendly reply (short, informal "sen", 1-2 sentences, at most one emoji, ends by saying what can be sent), NO model call for the reply, NO quota; recorded as a failed `router` job so only router cost hits the monthly budget (`A:api/src/ai/ai-replies.ts:1-6, 13-46`; `ai-preflight.ts:64-79`; tests `A:api/test/ai-nontask.test.mjs:48, 89`).
- FACT: guard replies (`rate`, `busy`, `too_big`, `paused`) are also canned, model-free, quota-free (`ai-replies.ts:48-79`); thresholds in `DEC:36` (6 msg/min, 1 active job, image <= 10 MB, 10-min pause on repeat).

### 1.5 Feedback: thumbs + reasons + Opus re-check queue
- FACT: compact row under EVERY solution: 👍 👎 + "📤 Ulashish" url button (`A:api/src/ai/ai-feedback.ts:52-59`; test `ai-feedback.test.mjs:261`). `callback_data = fb:<jobId>:<code>` (`ai-feedback.ts:38-46`).
- FACT: only the job's owner can rate and only a solved job (`ai-feedback.ts:109-114, 167-169`); one row per (job,user), repeat is a no-op, switching clears reason and withdraws a pending re-check (`ai-feedback.ts:124-145`).
- FACT: 👎 opens 4 reasons (Noto'g'ri javob / Tushunarsiz / Format buziq / Boshqa; `ai-feedback.ts:22, 61-64`). Only "wrong" files `recheck_status="requested"` (`ai-feedback.ts:148-161`); `scripts/ai-recheck.mjs` runs the Opus verify and adds cost to the original job (`ai-feedback.ts:8-9`). Admin metric: 7-day 👍 share + top reasons + re-check counts (`ai-feedback.ts:221-266`).
- Decision 5: inline buttons AND the `message_reaction` update both count (`DEC:67`).

### 1.6 Reactions as signals
- FACT: reactions by the user on the bot's result message map to feedback: ❤ 👍 🔥 = up, 👎 💩 = down (`ai-feedback.ts:83-84`). Only emojis ADDED by this update count; mixed/unmapped -> ignored; removing a reaction never deletes feedback (`ai-feedback.ts:92-103`). Matching uses `resultMsgId` stored in job meta (`ai-feedback.ts:198-219`, `ai-solve.service.ts:441-460`). Requires `message_reaction` in webhook `allowed_updates` (`bot-core index.ts:603-613`).

### 1.7 Referral
- FACT: `/start ref_<userId>` binds once; when the referee's FIRST solve completes both sides get +2 bonus attempts valid 30 days; referrer capped +20 per Tashkent month; guards: self-referral, repeat bind, same Telegram id, referrer blocked, referee already solved, 30 binds/referrer/day (`A:api/src/ai/ai-referral.ts:1-8, 29-32, 72-94, 106-132`; tests `ai-referral.test.mjs:58, 84, 98`). Bonus is consumed only after the daily free limit is used and only for `solve` (`ai-referral.ts:9-20`, `A:api/src/ai/ai-quota.ts:100-101`). Share button + deep link (`A:api/src/ai/ai-share.ts:31-44`); watermark `🤖 @bot` only on guest/shared copies, never on normal private solutions (`ai-share.ts:21-29`).

### 1.8 Quotas per intent, Pro
- FACT: free daily per Tashkent day: solve 3 (admin-tunable), explain 5, create 1 (`ai-quota.ts:23-27`); counted per job KIND so intents do not eat each other (`ai-quota.ts:29-30`). Pro (400 Stars/month): 10/15/2 + weekly 50 solves, never worse than free (`ai-quota.ts:33-37, 77-82`; decision 7b `DEC:69`). Order in `decideQuota`: disabled -> monthly budget (reserve for in-flight) -> admin unlimited -> weekly cap -> daily -> bonus -> paid credit -> deny; fail-closed (`ai-quota.ts:84-104`). On a DAILY deny only, an active "⭐ Pro'ga o'tish" button is shown; budget/disabled get none (`A:api/src/ai/ai-ui.ts:89-95`). A failed or stopped job refunds the attempt (`ai-stop.ts:1-12`; `ai-solve.service.ts:464-468`).

### 1.9 Other UX (for completeness)
- /start: greeting + Mini App buttons + "📝 Namuna masala" button that sends a PRE-SOLVED static sample, no model, no quota, no job (`bot-core index.ts:357-416`, `A:api/src/ai/ai-onboarding.ts:1-13, 34-65`).
- Guest mode: bot summoned by @mention in a chat it is not a member of; if the summon text has no digit, the REPLIED-TO message is the task (`index.ts:137-148`, line 145); waits ~12 s for the job, else "tayyorlanyapti, natijani botda yuboraman" + deep-link button, result delivered privately; quota charged to the CALLER; guard/router apply (`A:api/src/ai/ai-guest.ts:13-25, 121-124`); short plain text only, 900 chars (`ai-guest.ts:80-104`); watermark added to the shared copy.
- Progress: `sendMessageDraft` progress with a stop button (`ai-solve.service.ts:794-828`, `ai-stop.ts`); results go to per-subject private-chat topics, drafts stay in the main chat (`A:api/src/ai/ai-topics.ts:1-8, 61-72`); colored buttons with automatic retry without `style` if Telegram rejects (`ai-ui.ts:44-71`, `bot-core index.ts:664-675`); "Kun masalasi" channel post 08:00/20:00 (`A:api/src/ai/ai-daily.ts:1-25`).

---

## 2. B's equivalents today

| Topic | B behaviour | Evidence |
|---|---|---|
| Reply surface | Rich/markdown reply in the group, as a reply to the task message, in the owner's name; `pages_only` groups get handwritten-notebook page images instead; figures drawn from declarative specs | `B:tgsolver/service.py:323-425, 1019-1027`; `B:config.json` (`pages_only`, `handwrite`) |
| Always-on disclosure | Every posted answer ends with a fixed quote "solved with AI (Claude), independently checked; if you find an error write under the answer, it will be re-checked", added by code, never omitted; language chosen from the reply text | `B:tgsolver/disclosure.py:1-30, 73-78`; used at `service.py:1013-1014` |
| Gate -> group vs draft | Reply goes out only if verifier says correct, statement matches, confidence >= `min_confidence` 0.5, format fits phone, chat is live; otherwise a DRAFT in Saved Messages | `service.py:972-1018`, `config.json` |
| Warnings instead of withholding | Three gates (chem, calc, reading) post WITH a warning quote ("could not fully verify one equality... write under the answer") because they only stopped right answers (DECISION-004); every other gate still drafts | `service.py:961-969, 1009-1012`; `disclosure.py:33-70` |
| Drafts to Saved | Card "📝 Qoralama · chat · sender", reason as a quote, hidden link to the original, send by replying `.send` (or `.send remark` to re-solve with a remark) | `service.py:426-446, 630-646` |
| Draft reasons that matter | `draft_need_clarification` (model says unclear) and `draft_cannot_solve`: the draft text is the model's note, not a solution | `service.py:926-928` |
| Questions (`asked`) | Only when triage=task, model gave `question`, not forced, no earlier answer, chat live, and questions in the last hour < `max_questions_per_hour` (3); question is plain text, no LaTeX/links/@ (`QUESTION_BAD`); the person's reply is merged with the original request | `service.py:916-925, 760-772, 813-823`; `QUESTION_BAD` at `service.py:60`; `config.json` |
| Uncertainty in prompt | `need_clarification` = "unreadable, ambiguous, or incomplete" with a `question`; `reading_changed` marks an assumed typo; B's prompt has NO assume-and-state rule except the "general question without a problem" case (pick an example, label it "Namuna misol:") | `B:prompts/solve.md:22-27, 72-80, 144-148, 161-163` |
| Reactions | B puts a reaction (👀 ✍ 🤔 👍 ladder, first one the group allows) on a request once triage says "task" in a live group, turns it into 👍/👌/💯/🔥 when answered, removes it on any other ending; allowed set read once a day per group | `B:tgsolver/reactions.py:1-20, 47-99`; `service.py:893-896, 803-805` |
| Owner commands | `.solve [note]` on an old message, `.fix remark` on B's answer (re-solve with a correction, keep what was right), `.undo` (delete B's answer), `.send`, `.stat`, `.pause/.live/.conf/.block` etc. Command message is deleted from the group after pickup | `B:tgsolver/control.py:15-43`; `service.py:536-693, 603-628` |
| Negative signals | (a) A reply to B's answer ("this is wrong") makes B re-check the task thread: `disputed` -> solve again from scratch, max 3 re-checks per answer then owner decides; (b) a verifier contradiction with an earlier answer drafts unless disputed; (c) deleted own reply is excluded from "earlier answers" context | `service.py:833-836, 991-996`; `B:tgsolver/store.py:168-178` |
| Deleted replies | Stats count 17 deleted of 684 sent reply messages (2.5%). In code the only path that sets `deleted=1` is `.undo` | `B:docs/STATS_2026-11-17.md:113`; `service.py:621-628`; `store.py:200-201`; see Open Question 1 |
| Language | Static per chat: Uzbek default, `config.json` `languages` map (only `Alg_Matan` = ru); `WRITE_IN`/`CHECK_IN` prompt suffixes; `lint_reply(message, language)`; no per-sender detection | `service.py:774-776, 871-872, 119-130`; `config.json` |
| Small talk / non-task | Never replied to. Pure-small-talk words filtered before any model call; the rest through Haiku triage; `kind none` -> ignored | `service.py:56-83, 485-490 (chatter), 885-887` |
| Private chats | Students not in the owner's contacts, task-like text/photos only, owner-busy 30 min rule, bots/service ids ignored | `B:tgsolver/dms.py:1-30, 60-98`; `config.json` `watch_dms` |
| Quotas / abuse | None per user. Only `max_questions_per_hour`, `max_attempts`, `max_age_minutes`, `.block` | `config.json`; `service.py:520-535` (batches from blocked senders are finished as "blocked"; no rate limit seen in the files read) |
| Latency / progress | Reaction as the only progress signal (median 108 s); no draft/typing indicator | `reactions.py:1-12`; STATS line 119 |

---

## 3. Which A behaviours would help B (mapped to B's measured pain)

Pain 1: 40 draft_need_clarification + 23 draft_cannot_solve = 63 requests that end as a draft the owner must handle by hand. 34 questions were asked publicly (cap 3 per hour).
Pain 2: 17 replies later deleted (2.5%); trust cost is the biggest in public.
Pain 3: median 108 s latency to a reply.
(There is no B-side number for wrong answers; correctness is not measured, STATS line 3.)

| A behaviour | B pain it could touch | How (INFERENCE) |
|---|---|---|
| 1.2 assume-and-state | the 40 draft_need_clarification and the 34 questions | A model that returns a labelled assumed solution instead of "unclear" would turn some drafts into sendable drafts (owner reads the `Taxmin` line and sends with `.send`). Needs a B measurement: of the 40, how many had a most-likely reading. B already does this partly via `reading_changed` -> warning (`service.py:967-969`). |
| 1.2 (restricted form) "ask only if statement missing" | 34 questions | Fewer public questions in the owner's name; but B's questions are already capped (3/h) and cleaned. Gain unknown. |
| 1.5/1.6 reasons + recheck queue, reactions as signals | 17 deleted (no reason attached); owner has no cheap way to learn "this reply was bad" except `.undo`/replies | Reading reactions on B's own replies and replies "xato" as a recheck trigger would give a reason distribution for deleted/unwelcome replies. Technically unverified for a userbot (UNVERIFIED: needs polling reactions via MTProto `messages.getMessagesReactions` or `raw_call`; the bot-side `message_reaction` update does not exist for userbots). |
| 1.1 short + expandable | median 108 s | Shorter output reduces generation time, but B's dominant steps are solve + Opus verify + repair (STATS usage table lines 137-138). I can NOT tie 108 s to answer length from the B numbers given: no evidence. B's `format.md` explicitly demands complete steps and says length is not a concern (`B:prompts/format.md:64, 69`), a deliberate owner choice. B already has `<details>` collapsible sections (`format.md:34, 49`): the "expand" half exists without a button. |
| 1.3 language detection per message | none of the given numbers | B has a static per-chat language; per-sender detection would help only in mixed-script groups. No B metric shows language errors, so benefit is unproven. |
| 1.4 non-task replies | none | B's strategy is silence; replying to chatter from the owner's account is noise. |
| 1.7 referral, 1.8 quotas/Pro, 1.9 onboarding/guest/topics/daily | none | B has no users to onboard or bill. |
| Draft-with-reason UX (B already has) | 63 + 122 drafts | A's `reason`-coded feedback buttons suggest putting 4 coded reasons on B's drafts decisions (sent / edited / discarded) to learn why a draft was not sent: needs a way to record the owner's action (`.send`, `.send remark`, nothing). INFERENCE. |

---

## 4. Portability per behaviour

Risk scale: LOW / MEDIUM / HIGH. Public-owner-name risk is stated explicitly.

| # | A behaviour | Verdict | Risk and notes |
|---|---|---|---|
| 1 | Short answer + "Batafsil" button | ADAPT (partly NOT APPLICABLE) | A userbot cannot attach bot inline buttons to its own messages (UNVERIFIED for premium/other features; assume no). Replace "button" by `<details>` expansion that B already uses (`format.md:34`) or by a second reply on `.fix`/`.more`. MEDIUM: in a public group a shortened answer that omits a step is read as the owner's weaker answer; B's owner chose "nothing shortened" for pages_only groups (`format.md:56`). Needs a measured test on a sample of groups. |
| 2 | Assume-and-state (`**Taxmin.**`) | ADAPT | Only as a DRAFT path first: for need_clarification the model also returns an assumed solution, the draft card shows the `Taxmin` line, owner sends with `.send`. HIGH if posted straight to a public group (a wrong guess under the owner's name; students copy answers). MEDIUM as draft. Keep the rule "never change a clearly written number or sign" (already B's `solve.md:25-27`). |
| 3 | "Ask one short question only when the statement is missing" | ADAPT | LOW. Tighten B's `need_clarification` definition; keep the 3/h cap and the plain-text question rule. |
| 4 | Language script detection + lint + rewrite pass | ADAPT | LOW-MEDIUM. Detection per request could pick Uzbek Latin/Cyrillic/Russian for B (`detectReplyLang` is pure, no I/O, `ai-lang.ts:58-72`, TS port needed; B is Python, A also has `A:ai-worker/aisolver/router.py:86,124` in Python = directly reusable). Risk: a group whose owner-set language is deliberate (Alg_Matan = ru) must stay overrideable; don't flip language on one Latin-letter message inside a Cyrillic group. |
| 5 | Router heuristic (intents, strong-math guard) | ADAPT (partial) | B already has `is_small_talk` + Haiku triage. The one idea worth porting is the "never lose a real formula to a non-task verdict" guard (`ai-router.ts:158-159`). LOW. |
| 6 | Non-task canned replies | NOT APPLICABLE | HIGH if used: greetings/thanks answered by the owner's account in a public group. |
| 7 | Guard replies (rate/busy/too_big/paused) | ADAPT for private DMs only | B reads strangers' DMs (`dms.py`). A per-sender rate limit (6/min, 1 active job) would protect the Pro/Opus budget; the reply text must not be sent (silence) or the owner's account answers like a bot. MEDIUM. |
| 8 | 👍/👎 buttons + 4 reasons | NOT APPLICABLE as buttons; ADAPT as signals | Userbot has no inline keyboard. Signals available to B: reactions by others on B's reply (see Q2), textual replies (already handled), deleted reply, `.undo`. Rule from A worth keeping: only the owner of the job should rate it (`ai-feedback.ts:109-114`): in a group ANYONE can react, so a 👎 from one person must never auto-retract or auto-repost; it should only raise a recheck draft to Saved. |
| 9 | Opus recheck queue on "wrong" | ADAPT | B already re-solves on dispute and caps at 3 (`service.py:991-993`). A's twist is a separate queue with cost booked to the original job and a "recheck result" record; B could log recheck results in `jobs`. LOW. |
| 10 | Reaction-sentiment mapping (add-only, mixed ignored) | ADAPT | The mapping logic (`ai-feedback.ts:83-103`) is pure and portable. Data source differs (see 8). Do not treat 😢/🤔/😡 etc. as signals without a decision. LOW. |
| 11 | Referral/share/watermark | NOT APPLICABLE | Watermark is the opposite of B's disclosure note (`disclosure.py`): B must stay as is. |
| 12 | Quotas per intent / Pro / Stars | NOT APPLICABLE | One owner, no billing. The only transferable mechanic is "budget reserve for in-flight jobs, fail-closed" (`ai-quota.ts:84-89`) if B ever adds a daily spend cap (STATS line 143 shows $126.93 API-equivalent in 11.9 days). INFERENCE. |
| 13 | Onboarding static sample, /start, /help, /til | NOT APPLICABLE | B's control surface is `.help` in Saved (`control.py:21-43`). |
| 14 | Guest mode, topics, Mini App, daily post, stop button | NOT APPLICABLE | B's equivalent of "reply-to is the task" is `.solve` as a reply (`service.py:648-672`). |
| 15 | Always-warn-and-post for unverified (`ai-solve.service.ts:430-432`) | NOT APPLICABLE as-is | A posts a solution the verifier did not fully confirm with a "⚠️ Tekshiruvchi... to'liq tasdiqlamadi" quote. B withholds those (draft) because the owner's name is on it (`service.py:997-998`); only three narrow gates are warn-and-post (DECISION-004). Do not widen. |
| 16 | Progress in the chat (draft message + stop) | NOT APPLICABLE | Bot API only. B already uses the reaction as progress (`reactions.py`). |

---

## 5. Open questions

1. What do the 17 deleted replies actually represent? In code only `.undo` marks a sent row deleted (`service.py:621-628`, `store.py:200-201`); there is no polling that notices a reply deleted by the group, an admin, or a guard bot. If the 17 are all `.undo` they are the OWNER's own negative signal, not the group's; the count may also miss replies removed by others. Also the 2.5% is 17 of 684 reply messages (parts), not of 471 replies. Check before using it as a quality metric.
2. Can a userbot read reactions on its own messages cheaply (MTProto `messages.getMessagesReactions` / message objects with `reactions` through `get_messages`)? UNVERIFIED. Needed for the "reactions as signals" port.
3. Of the 40 draft_need_clarification: how many had a plausible most-likely reading? A sample review (owner or a Haiku pass) is the cheapest test of whether assume-and-state helps. Also, of the 23 draft_cannot_solve, what share were refusals for non-math reasons?
4. Is the owner willing to let an assumption-labelled answer go to a group at all, or only to Saved? (reputation decision, not technical).
5. Is a shortened solution acceptable in B's groups? `format.md` says no for pages_only groups; there is no B measurement on how readers react to short vs complete answers. A's evidence (judge scores `DEC:7`) is from a private student chat with a judge model, not from group readers.
6. A's decisions 1, 2, 3 were "HALI YO'Q" at the time of writing (`DEC:6-8`) and later deployed (`DEC:19-47`). I did not re-verify that the 9-rule short style is the live default today; check `A:api/src/ai/ai-solve.service.ts:438` (`res.style === undefined || "short"`) against the running config before copying wording.
7. Language: should a per-message script detector override `config.json languages`, or only be used for groups with no entry? A has no precedent: it is per-user, not per-group.
8. B's disclosure note (always added) vs A's reply tone ("sen", emoji): not comparable; do not import A's canned tone into B's public replies. Owner decision needed if any tone alignment is wanted.
9. Rate-limit for private DMs (7): needs the owner's view that B may stay silent to abusive senders; `.block` exists but is manual.

Not read in this chunk: tests `ai-lang.test.mjs`, `ai-router.test.mjs`, `ai-share.test.mjs`, `ai-topics.test.mjs`, `ai-ui.test.mjs`, `ai-onboarding.test.mjs`, `ai-guest.test.mjs` (existence confirmed in `A:api/test/`), `ai-daily.service.ts`, `ai-guard.ts`, `ai-pro.ts`, `ai-queue.service.ts`; B `figure.py`, `handwrite.py`, `plan.py` (read only their module docstrings, not relevant to UX decisions).
