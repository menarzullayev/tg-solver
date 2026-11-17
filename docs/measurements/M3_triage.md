# M3: triage with Haiku (production) against Sonnet, offline

Date: 2026-11-17. Aggregates only: no message text, names or usernames. Case ids are `jobs.job` numbers of a private database.

## Setup and limits (read first)

- Sample: 229 cases drawn with seed 20261117 from group jobs in a COPY of `state.db` (private chats and answers to our questions excluded). 229 usable (gold and both candidates returned). Failed calls: gold 0, haiku 0, sonnet 0.
- Stratified, NOT the real mix: ignored 100, replied 80, draft 40, asked 25, checked_ok 25, skipped_answered 30. Eligible group jobs in the copy: ignored 4327, replied 61, draft 28, asked 8, checked_ok 6, skipped_answered 26. Photo cases exist only where the photo is still on disk (the service keeps photos 24 h), so photo cases are recent and few.
- Each case is rebuilt as `service.process` sends it to triage (same `prompts/triage.md`, 15-message context, 30-minute photo window, `[ANSWERED]` marks, first-look cascade for text with earlier photos). The small-talk pre-filter is upstream of triage and is not part of this measurement.
- **GOLD is one Opus label per case (`opus`, effort medium), same prompt plus a six-label instruction (task, check, needs_image, chatter, ad, other). It is an unverified model label, not a human one. Opus shares a model family with the candidates, so a shared blind spot looks like agreement (the same weakness as the sibling project's group evaluation).** Gold actionable = task or check; everything else = none.
- Candidates ran with `--effort low --max-budget-usd 0.05` per call (production uses default effort and no budget), so these are low-effort Haiku and Sonnet. Single run per case, no repetition: run-to-run noise is not measured.
- Gold distribution on the usable cases: chatter 135, task 65, other 11, check 7, ad 7, needs_image 4.

## Main result

Usable n = 229; gold actionable = 72, gold none = 157.

| | Haiku | Sonnet |
|---|---|---|
| Missed real tasks (gold task/check, model none) | 3/72 = 4% (CI 1-12%) | 3/72 = 4% (CI 1-12%) |
| of which gold task / gold check | 3 / 0 | 1 / 2 |
| False jobs (gold none, model task/check) | 13/157 = 8% (CI 5-14%) | 8/157 = 5% (CI 3-10%) |
| Kind agreement with gold (3 classes) | 212/229 = 93% | 218/229 = 95% |
| Mean cost per case (API-equivalent USD) | 0.0007 | 0.0124 |
| Mean calls per case (first look + full) | 1.02 | 1.01 |
| Latency mean / median / p90 (s, whole case) | 4.2 / 4.0 / 5.2 | 3.8 / 3.5 / 4.8 |

Paired on 3-class agreement with gold: Haiku right and Sonnet wrong 8, Sonnet right and Haiku wrong 14, exact McNemar p = 0.29.
Haiku missed and Sonnet caught: 3. Sonnet missed and Haiku caught: 3. Haiku and Sonnet gave different kinds on 22 of 229 cases. Gold cost: $5.99.

## Confusion matrices (rows gold, columns model)

Haiku

| gold \ model | task | check | none |
|---|---|---|---|
| task | 61 | 1 | 3 |
| check | 0 | 7 | 0 |
| none | 9 | 4 | 144 |

Sonnet

| gold \ model | task | check | none |
|---|---|---|---|
| task | 64 | 0 | 1 |
| check | 0 | 5 | 2 |
| none | 6 | 2 | 149 |

## By input type

| segment | n | gold act | Haiku missed | Sonnet missed | gold none | Haiku false | Sonnet false |
|---|---|---|---|---|---|---|---|
| text only | 133 | 37 | 3 | 3 | 96 | 11 | 7 |
| with photos | 96 | 35 | 0 | 0 | 61 | 2 | 1 |

## Production decision against gold

`jobs.outcome == 'ignored'` is read as production none, every other outcome as actionable. `skipped_answered` never reached triage (the owner had already answered), so a second row leaves it out.

| set | n | agree | prod missed (gold act) | prod false (gold none) |
|---|---|---|---|---|
| all cases | 229 | 172 (75%) | 0/72 | 57/157 |
| without skipped_answered | 203 | 171 (84%) | 0/71 | 32/132 |

Per production stratum:

| stratum | n | agree | prod missed | prod false | gold counts |
|---|---|---|---|---|---|
| ignored | 100 | 100 | 0/0 | 0/100 | chatter 89, ad 7, other 4 |
| replied | 61 | 55 | 0/55 | 6/6 | task 55, chatter 3, other 2, needs_image 1 |
| draft | 28 | 8 | 0/8 | 20/20 | chatter 15, other 5, task 5, check 3 |
| skipped_answered | 26 | 1 | 0/1 | 25/25 | chatter 25, task 1 |
| asked | 8 | 4 | 0/4 | 4/4 | task 4, needs_image 3, chatter 1 |
| checked_ok | 6 | 4 | 0/4 | 2/2 | check 4, chatter 2 |

## 'Haiku first, Sonnet on doubt' replayed offline

Triage has no confidence field, so 'doubt' is approximated from what the service has at triage time. These rules were written down before the numbers were read, but they are tested on the same cases that measure them (no hold-out), so treat the result as optimistic.

| policy | missed tasks | false jobs | cost per case (sample) | sent to Sonnet (sample) | cost per case (real mix, ESTIMATE) | sent to Sonnet (real mix) |
|---|---|---|---|---|---|---|
| Haiku only | 3/72 | 13/157 | 0.0007 | 0 | 0.0006 | 0% |
| Sonnet only | 3/72 | 8/157 | 0.0124 | 229 | 0.0104 | 100% |
| Haiku, Sonnet when Haiku says none | 0/72 | 18/157 | 0.0076 | 147 | 0.0098 | 93% |
| Haiku, Sonnet when none and (photo, digit or '?') | 2/72 | 16/157 | 0.0051 | 89 | 0.0068 | 60% |
| Haiku, Sonnet when none and the message has a photo or digit/'?' or no text | 2/72 | 17/157 | 0.0052 | 90 | 0.0069 | 60% |

## Reweighted to the real job mix (ESTIMATE)

All replayable group jobs, counting those whose photo is gone as if they behaved like the sampled photo cases: ignored 5033, actionable 654. Gold actionable rate under that mix: about 64 per 1000 triaged messages. The mix is by production outcome, whose own errors are not corrected.

| per 1000 triaged jobs | Haiku | Sonnet |
|---|---|---|
| missed real tasks | 2.7 | 2.7 |
| false jobs | 11.6 | 15.1 |

## Disagreeing case ids (gold vs model; no text)

- Haiku missed real tasks: [154, 1281, 3835]
- Haiku false jobs: [61, 153, 1321, 1374, 1472, 2809, 3597, 3956, 4141, 4861, 5009, 5531, 5815]
- Sonnet missed real tasks: [559, 2045, 2250]
- Sonnet false jobs: [148, 149, 1472, 2970, 3017, 3729, 5009, 5531]
- Haiku vs Sonnet differ: [61, 148, 149, 153, 154, 559, 1281, 1321, 1374, 2045, 2250, 2809, 2970, 3017, 3597, 3729, 3835, 3956, 4141, 4861, 5809, 5815]
- Production missed (gold act, outcome ignored): none
- Production false (gold none, actionable outcome): [61, 148, 149, 151, 153, 339, 448, 616, 620, 623, 625, 626, 630, 631, 637, 805, 826, 835, 1020, 1086, 1090, 1321, 1374, 1472, 1634, 1635, 1665, 1727, 2067, 2088, 2104, 2108, 2598, 2809, 3017, 3259, 3300, 3302, 3308, 3357, 3597, 3729, 3956, 4141, 4861, 5009, 5196, 5531, 5538, 5539, 5542, 5543, 5544, 5545, 5546, 5547, 5815]

## Recommendation: keep Haiku for triage (no Sonnet escalation)

Numbers behind it (n = 229, one run, gold = one unverified Opus label):

- **Missed real tasks, the error that matters most: equal.** Haiku 3/72 (4%, CI 1-12%), Sonnet 3/72 (4%, CI 1-12%), and they are different cases: Haiku-only misses 3, Sonnet-only misses 3. All six misses are short, context-dependent messages (a one-line follow-up, a bare number, a table row, a request for study material) where the gold label itself is arguable. No evidence that Sonnet finds tasks Haiku does not.
- **False jobs: Sonnet is lower, not reliably.** 8/157 against 13/157, paired McNemar p = 0.29 (Haiku-only right 8, Sonnet-only right 14 on 3-class agreement). The extra Haiku false jobs cost one Opus solve each, so this is the only point in favour of Sonnet; the sample cannot separate it from noise.
- **Cost: about 17 times.** $0.0124 against $0.0007 per case in the sample, $0.0104 against $0.0006 under the real job mix (API-equivalent USD, warm prompt cache). At the last-7-day volume of about 580 triaged jobs a day, Sonnet for every triage adds about $5.7 a day of API-equivalent usage for no gain in missed tasks. Latency is the same (about 4 s).
- **"Haiku, Sonnet on doubt" does not pay here.** Triage has no confidence field. Escalating every Haiku "none" removes the 3 misses (0/72) but sends 93% of real traffic to Sonnet ($0.0098 per case) and adds false jobs (18/157, the union of both models' errors). A narrower rule (photo, digit or '?') sends 60% to Sonnet ($0.0068), still leaves 2/72 missed and 16/157 false. These rules were tried on the same cases that score them, so even this is optimistic.
- **Production against gold.** The recorded production decision never missed a gold task in this sample (0/72), and agreed with gold on all 100 'ignored' cases (so Opus finds no hidden task among them, 0/100, CI 0-4%). Where production acted, gold calls 57 of 129 cases not a task (32 of 132 without `skipped_answered`, which never reached triage). Old prompt versions, default effort and the owner's later commands all sit behind those outcomes, so this is a description, not a verdict on today's Haiku.

What would change the recommendation: more than a handful of real misses in a larger or human-labelled set, or a measured downstream cost of false jobs high enough to justify $5 a day. Cheaper lever to try first, not measured here: tighten the triage prompt against the chatter patterns behind the false jobs.

## Limits

- n = 229 (72 gold actionable, 157 gold none), single run per call, no repetition: Haiku and Sonnet re-run on the same input can differ; run-to-run noise is not measured. Intervals are wide (a 4% miss rate has a 1-12% interval).
- Gold is one Opus label (effort medium), unverified by a human and from the same model family as the candidates. A shared blind spot would look like agreement; a gold mistake counts against whichever model disagrees with it.
- Candidates ran at `--effort low`; production uses the default effort. Haiku at default effort was not measured.
- The sample is not the real mix. It holds 100 'ignored' and 129 actionable jobs, because only 129 actionable group jobs could be rebuilt: the others lost their photos (kept 24 h) or answered one of our questions. Photo cases are recent and few. The real-mix rows assume that jobs whose photo is gone behave like the sampled photo cases.
- Production outcomes come from prompt versions and settings of their time; text-only jobs reach back weeks, photo jobs only about a day.
- The small-talk pre-filter (`is_small_talk`) and DM jobs are outside this measurement.
- Costs are the CLI's API-equivalent estimates with a warm cache, not money spent. Total spent on this measurement: $8.98 of the $15 cap (gold $5.99, Haiku $0.16, Sonnet $2.83).
