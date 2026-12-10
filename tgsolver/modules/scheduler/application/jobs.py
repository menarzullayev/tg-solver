"""Job queue, pre-triage, retries and the survival check (moved from service.py, PR C)."""

import collections
import contextlib
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import structlog

from tgsolver.modules.solve.domain import llm_errors
from tgsolver.modules.solve.domain.smalltalk import is_small_talk
from tgsolver.modules.storage.domain import retry_policy as policy
from tgsolver.modules.storage.domain import survival_policy
from tgsolver.modules.telegram.application.ports import OutboxPort
from tgsolver.modules.telegram.domain import control_policy, dm_copy_policy, dm_watch_policy
from tgsolver.modules.telegram.domain.mcp_protocol import McpError
from tgsolver.modules.telegram.domain.messages import BOT_SENDER, message_ts, sender_of

log = logging.getLogger("tgsolver")


class PreDoneError(Exception):
    """Ends a pre-triage run (process(pre=True)): it stops after the triage call, or at any early
    ending, and writes nothing a real job writes (no job file, no store.finish, no reaction,
    no counters)."""


class SchedulerMixin(OutboxPort):
    """The job loop, mixed into Service."""

    # ---------- polling ----------
    def poll(self) -> Any:
        my_id = self.cfg["my_user_id"]
        try:
            private = [c for c in self.dms.scan() if c not in self.rt.chats]
        except Exception as e:  # a failed scan must never stop the groups
            log.warning("private chats not scanned: %s", e)
            private = list(self.dms.active)
        chats = [*self.rt.chats, self.me, *private]
        due = (
            set(self.watch.due(chats, my_id, max_wait=self.next_wake()))
            if self.events_on()
            else set(chats)
        )
        for chat in chats:
            if chat not in due:
                continue
            mine = self.is_me(chat)  # Saved Messages: only commands matter there
            dm = chat in private  # a student's private chat (owner decision of 2026-11-09)
            scope = (
                control_policy.ME_COMMANDS
                if mine
                else set()
                if dm
                else control_policy.GROUP_COMMANDS
            )
            last = self.store.last_seen(chat)
            # a group added again with .add: what was written while it was not watched is history
            added = (
                None
                if mine
                else self.dms.since(chat)
                if dm
                else self.rt.chats.get(chat, {}).get("added")
            )
            msgs = self.fetch(chat, 50)
            if (
                last is not None
                and msgs
                and min(m["id"] for m in msgs) > last + 1
                and len(msgs) >= 50
            ):
                msgs = self.fetch(chat, 200)
            for m in sorted(msgs, key=lambda m: m["id"]):
                if dm:
                    # a private chat keeps only what looks like a problem; the owner's own messages
                    # keep
                    # no text, only their time (the half-hour rule); the rest is not stored at all
                    sid, _ = sender_of(m)
                    if sid == my_id:
                        m = dict(m, text="", media=None)
                    elif dm_copy_policy.is_opt_out(m.get("text")) and self.store.dm_ever(sid):
                        # DECISION-018: someone we sent a copy to asks us to stop: never written to
                        # again
                        if not self.store.dm_optout_has(sid):
                            self.store.dm_optout_add(sid, "asked", m.get("text"))
                            self.count("dm_optout")
                            log.info("dm copies: %s asked to stop", sid)
                        continue
                    elif not dm_watch_policy.looks_like_a_task(m.get("text"), m.get("media")):
                        continue
                # a private chat seen for the first time: its newest messages are a student's
                # question,
                # not history (a group's first look only remembers what was said before)
                fresh = dm and added and message_ts(m) >= added
                if (last is None and not fresh) or (
                    last is not None and m["id"] > last and added and message_ts(m) < added
                ):
                    # first run, or written before the group was added: context only, never answered
                    sid, _ = sender_of(m)
                    self.store.add(chat, m, my_id, status="me" if sid == my_id or mine else "done")
                elif last is None or m["id"] > last:
                    # only the owner's own account can give a command, and each kind only in its
                    # place
                    sid, _ = sender_of(m)
                    parsed = control_policy.parse_command(m.get("text"))
                    is_cmd = sid in self.owners and parsed is not None and parsed[0] in scope
                    # a bot's post is kept as context but never reaches the model: group bots greet
                    # everyone who joins and post advertising, which only burned triage calls
                    chatter = (
                        not is_cmd
                        and not mine
                        and sid != my_id
                        and is_small_talk(m.get("text"), m.get("media"))
                    )
                    # a channel posting in its group (negative id): the admin's own quizzes and
                    # promotions,
                    # never answered (owner decision of 2026-11-08, Ozodbek_ximik11 155862)
                    channel = isinstance(sid, int) and sid < 0
                    # the owner is talking with this person right now: the service keeps out
                    busy = dm and sid != my_id and self.dms.owner_busy(chat)
                    status = (
                        "cmd"
                        if is_cmd
                        else "me"
                        if mine
                        else "done"
                        if BOT_SENDER.search(m.get("sender", "")) or chatter or channel or busy
                        else None
                    )
                    if self.store.add(chat, m, my_id, status=status):
                        log.info(
                            "new %s/%s from %s%s",
                            chat,
                            m["id"],
                            m.get("sender"),
                            " (command)" if is_cmd else " (small talk)" if chatter else "",
                        )

    def events_on(self) -> Any:
        return self.cfg.get("events", True) and self.watch.enabled

    # ---------- retry queue (R1) ----------
    @contextlib.contextmanager
    def retry_db(self) -> Any:
        """The persistent retry queue (data_dir/retry.db), opened for one operation: no handle
        stays open."""
        db = self.retry.open_db(self.data / "retry.db")
        try:
            yield db
        finally:
            db.close()

    def retry_status(self, chat: Any, last_id: Any) -> Any:
        """'pending' | 'done' | 'dropped' | 'stale' | None for the batch whose last message is
        `last_id`."""
        with self.retry_db() as db:
            return self.retry.status_of(db, (chat, last_id))

    def retry_attempts(self, chat: Any, last_id: Any) -> Any:
        with self.retry_db() as db:
            return self.retry.attempts_of(db, chat, last_id)

    def stale_summary(self, now: Any = None) -> Any:
        """At most one counts-only message an hour about requests that went stale after a 2 h
        infra outage."""
        with self.retry_db() as db:
            text = self.retry.summary_for_stale(db, now or time.time())
        if text:
            self.send(self.me, text)
        return text

    def finish_batch(self, batch: Any, outcome: Any, detail: Any) -> Any:
        """End a request without running it: the messages are done, the reaction (if any) comes
        off."""
        chat, ids = batch[0]["chat"], [r["id"] for r in batch]
        self.store.finish(chat, batch[0]["sender_id"], ids, outcome, detail)
        held = self.reacting.pop((chat, ids[-1]), None)
        if held is not None:
            self.reactions.finish(chat, held, answered=False)

    def job_failed(self, batch: Any, error: Any) -> Any:
        """One job raised. R1: the error is classified and the retry is scheduled in the
        persistent queue (infra: 1, 3, 10, 30 min ... up to 2 h, then 'stale'; content: the
        old bounded tries, then 'failed')."""
        chat, ids = batch[0]["chat"], [r["id"] for r in batch]
        key = (chat, ids[-1])
        expected = isinstance(error, (llm_errors.LLMError, McpError))
        if not self.cfg.get("retry_queue", True):  # the pre-R1 behaviour, in memory
            self.attempts[key] = self.attempts.get(key, 0) + 1
            log.log(
                logging.WARNING if expected else logging.ERROR,
                "batch %s failed (attempt %s): %s",
                key,
                self.attempts[key],
                error,
                exc_info=not expected,
            )
            if isinstance(error, McpError):
                self.tg.close()
            if self.attempts[key] >= self.cfg["max_attempts"]:
                self.finish_batch(batch, "failed", str(error))
                self.report_failure(key, error)
            return
        with self.retry_db() as db:
            dec = self.retry.record_failure(db, key, error, time.time())
        self.count("job_failed_" + dec.error_class)
        log.log(
            logging.WARNING if expected else logging.ERROR,
            "batch %s failed (%s, %s): %s",
            key,
            dec.error_class,
            dec.action,
            error,
            exc_info=not expected,
        )
        if isinstance(error, McpError):
            self.tg.close()
        if dec.action == "retry_at":
            self.count("retry_scheduled")
            return  # stays 'new'; skipped by cycle() until due
        if dec.action == "stale":
            self.count("retry_stale")
            self.finish_batch(batch, "stale", f"infra errors for 2 h: {str(error)[:200]}")
            return  # the hourly summary tells the owner, once
        self.count("retry_dropped")
        self.finish_batch(batch, "failed", str(error))
        self.report_failure(key, error)

    def run_job(self, batch: Any, run: Any) -> Any:
        with structlog.contextvars.bound_contextvars(  # on every log line of the job
            chat_id=batch[0]["chat"],
            user_id=batch[0]["sender_id"],
            message_id=batch[-1]["id"],
            handler="command" if batch[0]["status"] == "cmd" else "request",
        ):
            try:
                run()
            except Exception as e:  # any failure counts, so no request can loop forever
                self.job_failed(batch, e)
            else:
                if self.cfg.get("retry_queue", True):
                    with self.retry_db() as db:
                        for r in batch:
                            self.retry.mark_done(db, (r["chat"], r["id"]))

    def due_jobs(self, jobs: Any) -> Any:
        """Jobs whose retry time has come (or that never failed). Pending ones wait; ones the
        queue gave up on while they waited (2 h of infra errors) are closed as 'stale' without
        running."""
        if not self.cfg.get("retry_queue", True):
            return jobs
        ready = []
        with self.retry_db() as db:
            due = {tuple(k[:2]) for k in self.retry.due(db, time.time())}
            states = {
                (b[0]["chat"], b[-1]["id"]): self.retry.status_of(db, (b[0]["chat"], b[-1]["id"]))
                for b, _ in jobs
            }
        for batch, run in jobs:
            key = (batch[0]["chat"], batch[-1]["id"])
            state = states[key]
            if state == policy.PENDING and key not in due:
                continue
            if state == policy.STALE:
                self.finish_batch(batch, "stale", "retry window over before it could run")
                continue
            ready.append((batch, run))
        return ready

    # ---------- scheduling (T6) ----------
    def run_jobs(self, chat: Any, jobs: Any) -> Any:
        """The jobs of ONE chat, strictly in order (commands first, then batches by message id)."""
        try:
            for batch, run in jobs:
                self.run_job(batch, run)
        except BaseException:  # a worker must end cleanly; its other chats go on
            log.exception("%s: job thread failed", chat)
        finally:
            with self.sched_lock:
                self.inflight.discard(chat)

    def join(self) -> Any:
        """Wait for every job thread that is running."""
        with self.sched_lock:
            futures, self.futures = self.futures, []
        for f in futures:
            f.result()

    def dispatch(self, groups: Any, wait: Any = True) -> Any:
        """groups: {chat: [(batch, run), ...]}. One worker thread per chat; at most `workers` run
        at once. A chat that still has a thread running is left for a later cycle (its jobs
        stay 'new'), so one chat's jobs never overlap and never run out of order. workers == 1
        runs everything here, one after another."""
        if self.workers <= 1:
            for chat, jobs in groups.items():
                self.run_jobs(chat, jobs)
            return
        if self.pool is None:
            self.pool = ThreadPoolExecutor(max_workers=self.workers, thread_name_prefix="job")
        for chat, jobs in groups.items():
            with self.sched_lock:
                if chat in self.inflight:
                    continue
                self.inflight.add(chat)
                self.futures = [f for f in self.futures if not f.done()]
                self.futures.append(self.pool.submit(self.run_jobs, chat, jobs))
        if wait:
            self.join()

    # ---------- DECISION-017: look at a request while its sender is still settling ----------
    @staticmethod
    def pre_key(group: Any) -> Any:
        return (group[0]["chat"], group[0]["sender_id"], tuple(r["id"] for r in group))

    def pre_eligible(self, group: Any) -> Any:
        """A pending group worth a look before it settles: a watched group (not Saved Messages,
        not a private chat), the service not paused, the sender not blocked."""
        if not self.cfg.get("pretriage", True) or self.rt.paused:
            return False
        chat, sender = group[0]["chat"], group[0]["sender_id"]
        return chat in self.rt.chats and not self.is_me(chat) and str(sender) not in self.rt.blocked

    def next_wake(self) -> Any:
        """Seconds until the event wait must end so the loop is awake exactly when a request is
        due for its look (`pretriage_delay` after its last message) or has settled
        (`settle_seconds`); None when nothing is pending or "exact_wake" is off. Before this
        the loop slept to the end of a 15 s wait, so a batch that had settled could start up
        to 15 s late."""
        if not self.cfg.get("exact_wake", True):
            return None
        try:
            groups = self.store.pending_groups()
        except Exception:
            return None
        now, settle, delay = (
            time.time(),
            self.cfg["settle_seconds"],
            self.cfg.get("pretriage_delay", 4),
        )
        waits = []
        for g in groups:
            last = max(r["ts"] for r in g)
            if last + settle - now > 0:
                waits.append(last + settle - now + 0.2)
            if (
                self.pre_eligible(g)
                and self.pre_key(g) not in self.pre_started
                and last + delay - now > 0
            ):
                waits.append(last + delay - now + 0.2)
        return min(waits) if waits else None

    def schedule_pretriage(self) -> Any:
        """Start the look (photos downloaded, triage asked) for every pending request of a
        watched group that has been quiet for `pretriage_delay` seconds and is not ready yet;
        once per exact set of messages. When more messages follow, the set changes and the
        earlier look is simply not used."""
        if not self.cfg.get("pretriage", True) or self.rt.paused:
            return
        now = time.time()
        with self.pre_lock:
            for k in [k for k, (t, _) in self.pre.items() if now - t > 900]:
                del self.pre[k]
            for k in [k for k, t in self.pre_started.items() if now - t > 900]:
                del self.pre_started[k]
        delay, settle = self.cfg.get("pretriage_delay", 4), self.cfg["settle_seconds"]
        for g in self.store.pending_groups():
            age = now - max(r["ts"] for r in g)
            if age < delay or age >= settle or not self.pre_eligible(g):
                continue  # too fresh (more may follow), or settled: the real job starts now
            key = self.pre_key(g)
            with self.pre_lock:
                if key in self.pre_started:
                    continue
                self.pre_started[key] = now
            if self.pre_pool is None:
                self.pre_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pre")
            self.pre_pool.submit(self._pretriage, list(g))

    def _pretriage(self, batch: Any) -> Any:
        try:
            self.process(batch, pre=True)
        except PreDoneError:
            pass
        except Exception as e:  # a failed look costs nothing: the real job asks for itself
            log.info(
                "pre-triage of %s/%s not done: %s", batch[0]["chat"], [r["id"] for r in batch], e
            )

    def pre_get(self, key: Any) -> Any:
        with self.pre_lock:
            hit = self.pre.get(key)
        return hit[1] if hit and time.time() - hit[0] < 900 else None

    def cycle(self, wait: Any = True) -> Any:
        """One pass: read the chats, then hand the ready jobs to the workers. wait=False (the
        service loop) returns at once while jobs run, so the next poll is not held up by a
        slow solve."""
        self.poll()
        try:
            self.schedule_pretriage()
        except Exception as e:  # an optimisation must never stop the loop
            log.warning("pre-triage not scheduled: %s", e)
        try:
            self.stale_summary()
        except Exception as e:  # a notice must never stop the loop
            log.warning("stale summary not sent: %s", e)
        try:
            self.check_survival()
        except Exception as e:  # a check must never stop the loop
            log.warning("survival check failed: %s", e)
        groups: Any = collections.defaultdict(list)
        for r in self.store.commands():
            groups[r["chat"]].append(([r], lambda r=r: self.command(r)))
        if not self.rt.paused:  # commands are deliberate and run even when paused
            batches = []
            for b in self.store.ready_batches(self.cfg["settle_seconds"]):
                chat = b[0]["chat"]
                dm = str(chat).isdigit() and chat not in self.rt.chats and not self.is_me(chat)
                if dm and self.dms.must_wait():
                    continue  # stays 'new' until the contacts are known
                if str(b[0]["sender_id"]) in self.rt.blocked or (dm and self.dms.is_contact(chat)):
                    self.store.finish(
                        b[0]["chat"], b[0]["sender_id"], [r["id"] for r in b], "blocked"
                    )
                else:
                    batches.append(b)
            for b in sorted(batches, key=lambda b: b[0]["id"]):
                groups[b[0]["chat"]].append((b, lambda b=b: self.process(b)))
        with self.sched_lock:
            busy = set(self.inflight)
        groups = {chat: self.due_jobs(jobs) for chat, jobs in groups.items() if chat not in busy}
        groups = {chat: jobs for chat, jobs in groups.items() if jobs}
        if not self.rt.paused:
            self.backlog.add_job(groups, busy)
        mine = groups.pop(
            self.me, None
        )  # Saved Messages: owner management commands run here, in order
        if mine:
            self.run_jobs(self.me, mine)
        self.dispatch(groups, wait)

    def check_survival(self, now: Any = None) -> Any:
        """Owner, 2026-12-08: is each answer in a "survival_check" chat still there 10 minutes
        later? A removed one is reported in Saved Messages; a second removal in a row turns
        that chat to drafts only."""
        chats = [c for c in self.cfg.get("survival_check", []) if c in self.rt.chats]
        for chat, msg_id in self.survival_port.due(self.store, chats, now):
            try:
                res = self.tg.call("get_messages", {"chat_id": chat, "message_ids": [msg_id]})
            except Exception as e:  # unknown is not "removed": look again at the next poll
                log.warning("%s/%s: survival not checked: %s", chat, msg_id, e)
                continue
            gone = survival_policy.gone(res, msg_id)
            if gone is None:  # as above: look again at the next poll
                log.warning("%s/%s: survival not checked: %s", chat, msg_id, str(res)[:200])
                continue
            alive = not gone
            twice = self.survival_port.record(self.store, chat, msg_id, alive, now)
            log.info(
                "%s/%s: answer %s after 10 min", chat, msg_id, "still there" if alive else "REMOVED"
            )
            if alive:
                continue
            self.count("answers_removed")
            note = (
                f"**tg-solver: javob guruhdan o'chirildi**\n\n{chat}, xabar {msg_id} (10 daqiqa "
                f"ichida)."
            )
            if twice:
                self.rt.chats[chat]["live"] = False
                self.rt.save()
                note += (
                    "\n\nKetma-ket 2-marta: "
                    f"{chat} faqat qoralama rejimiga o'tkazildi. Qaytarish: `.live on {chat}`"
                )
            try:
                self.send(self.me, note)
            except Exception as e:
                log.warning("removal of %s/%s not reported: %s", chat, msg_id, e)
