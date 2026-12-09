"""Answering one batch: the pipeline from context to reply, draft or question (uncut; cut in later PRs)."""

import json
import logging
import re
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

from tgsolver.modules.checks.domain import arith, autofix, bio, chem
from tgsolver.modules.checks.domain.lint import lint_reply, place_figure, place_figures
from tgsolver.modules.runtime.application.state import ServiceState
from tgsolver.modules.scheduler.application.jobs import PreDoneError as PreDoneError
from tgsolver.modules.solve.application.answers import (
    chain_only,
    clean_question,
    cosmetic_difference,
    unwrap_json_message,
    with_situation,
)
from tgsolver.modules.solve.application.contracts import (
    ASSUME_DIRECTIVE,
    ASSUMED_NOTE,
    CHECK_IN,
    DEFAULT_BUDGET,
    DEFAULT_EFFORT,
    FIRST_LOOK_NOTE,
    FIRST_LOOK_SCHEMA,
    MAX_FIGURES,
    REPAIR_SCHEMA,
    SITUATION_SCHEMA,
    SITUATION_SYSTEM,
    SOLVE_SCHEMA,
    TRIAGE_SCHEMA,
    VERIFY_SCHEMA,
    WRITE_IN,
)
from tgsolver.modules.solve.application.prompts import prompt
from tgsolver.modules.solve.domain import langcheck_rules, llm_errors
from tgsolver.modules.storage.domain import retry_policy as policy
from tgsolver.modules.telegram.application.ports import NoMediaError as NoMediaError
from tgsolver.modules.telegram.application.ports import UnrenderedPagesError as UnrenderedPagesError
from tgsolver.modules.telegram.domain.disclosure import with_note, with_warnings
from tgsolver.modules.telegram.domain.mcp_protocol import McpError
from tgsolver.modules.telegram.domain.messages import is_image
from tgsolver.modules.telegram.presentation.figures import figures_text
from tgsolver.shared import i18n

log = logging.getLogger("tgsolver")


class ProcessMixin(ServiceState):
    """Answering one batch: the pipeline from context to reply, draft or question (uncut; cut in later PRs)."""

    def guards(self, stage: Any) -> Any:
        """{'effort':..., 'max_budget_usd':...} for self.llm.run, by stage; {} when config "llm_guards" is false."""
        if not self.cfg.get("llm_guards", True):
            return {}
        out = {}
        effort = {**DEFAULT_EFFORT, **self.cfg.get("effort", {})}.get(stage)
        budget = {**DEFAULT_BUDGET, **self.cfg.get("budget_usd", {})}.get(stage)
        if effort:
            out["effort"] = effort
        if budget:
            out["max_budget_usd"] = budget
        return out

    def add_situation(
        self, chat: Any, target: Any, ask: Any, model: Any, solved: Any, message: Any, paths: Any
    ) -> Any:
        """DECISION-025 (owner, 2026-12-08): when every drawing is a chain of computing steps, one call asks for the
        drawing of each problem's situation, put before its chains. Returns (figure specs, message), unchanged when the
        drawings already show the situation, there is no room, or the call fails (the chains still go out)."""
        specs = [f for f in solved.get("figures") or [] if f.get("needed")][:MAX_FIGURES]
        if not specs or not all(chain_only(s) for s in specs):
            return specs, message
        self.count("figures_chain_only")
        room = MAX_FIGURES - len(specs)
        try:
            if room < 1:
                raise ValueError(f"already {len(specs)} drawings")
            got = ask(
                "situation",
                model,
                SITUATION_SYSTEM + "\n\n" + prompt("figure"),
                f"<task>\n{solved['problem_statement']}\n</task>\n\n<solution>\n{message}\n</solution>\n\n"
                f"<figures>\n{json.dumps(specs, ensure_ascii=False)}\n</figures>",
                SITUATION_SCHEMA,
                paths,
                self.timeout("solve"),
            )
            new: dict[Any, Any] = {}
            for item in got.get("figures") or []:
                spec, before = item.get("figure") or {}, item.get("before")
                if (
                    spec
                    and not chain_only(spec)
                    and isinstance(before, int)
                    and 1 <= before <= len(specs)
                    and room > 0
                ):
                    new.setdefault(before, []).append(dict(spec, needed=True))
                    room -= 1
            if not new:
                raise ValueError("no usable situation drawing")
        except Exception as e:
            self.count("situation_failed")
            log.warning(
                "%s/%s: every drawing is a chain of steps and no situation was added: %s",
                chat,
                target,
                e,
            )
            return specs, message
        self.count("situation_added")
        log.info("%s/%s situation drawings added before %s", chat, target, sorted(new))
        return with_situation(specs, new, message)

    def unsolved_note(self, chat: Any, msg_id: Any, status: Any, text: Any) -> Any:
        """Owner decision of 2026-11-17: "cannot solve" and "needs clarification" are not answers. They used to be
        posted as drafts, so 8 of the 12 drafts in the owner's drafts group were "there is no task here" (one of
        them empty) and `.send` would have posted such an explanation in a group. The owner gets one short notice
        instead; nothing is stored as a draft, so there is nothing for `.send` to post."""
        dm = str(chat).lstrip("-").isdigit()
        link = (
            f"tg://openmessage?user_id={chat}&message_id={msg_id}"
            if dm
            else f"https://t.me/{chat}/{msg_id}"
        )
        excerpt = " ".join((text or "").split())
        excerpt = excerpt[:300] + ("…" if len(excerpt) > 300 else "")
        note = f"ℹ️ **{'lichka' if dm else chat}** · {self.UNSOLVED.get(status, status)}"
        if excerpt:
            note += f"\n\n> {excerpt}"
        self.send(self.me, f"{note}\n\n[Asl xabar]({link}) · qayta yechish: `.solve izoh`")

    def report_failure(self, key: Any, error: Any) -> Any:
        """Tell the owner in Saved Messages that a request was given up on."""
        chat, msg_id = key
        try:
            self.send(
                self.cfg["drafts_chat"],
                i18n.text("service-failed-title")
                + "\n\n"
                + i18n.text("service-message-link", chat=chat, id=msg_id)
                + "\n\n"
                + i18n.text("service-failed-error", error=str(error)[:300]),
            )
        except Exception as e:
            log.warning("could not report failure of %s: %s", key, e)

    # ---------- one request ----------
    def group_task_context(self, chat: Any, sender_id: Any, paths: Any, trace: Any) -> Any:
        """For a private chat: the person's task answered in a group in the last `dm_group_context_hours`
        (24), as text for the prompts, its photo appended to `paths` when there is room, and the answer
        texts for the contradiction check. ("", []) for a group or when there is none."""
        if not str(chat).isdigit() or chat in self.rt.chats:
            return "", []
        hours = self.cfg.get("dm_group_context_hours", 24)
        found = self.store.group_answers_for(sender_id, time.time() - hours * 3600)
        if not found:
            return "", []
        parts = []
        for group, task_id, text, posted in found:
            photo = ""
            if len(paths) < self.cfg["max_images"]:
                try:
                    paths.append(self.download(group, task_id))
                    photo = f" Its photo is image {len(paths)}."
                except Exception:  # removed from the group, or no picture: the text still helps
                    pass
            when = datetime.fromtimestamp(posted).strftime("%Y-%m-%d %H:%M")
            parts.append(
                f'<group_task chat="{group}" message="{task_id}" answered="{when}">{photo}\n'
                f"<group_answer>\n{text[:6000]}\n</group_answer>\n</group_task>"
            )
        trace["group_tasks"] = [[g, t] for g, t, _, _ in found]
        # first wording (2026-11-11 replay of 8860264905/1789022): "a question that brings no task of its own"
        # made triage call her question chatter and ignore it, so it now says plainly that it is a task
        block = (
            "\n\nThis person also posted a task in a group, and the group owner's account answered it there. "
            'A question in this private chat about that task (a step, a number, "is it X?") IS a task to '
            "answer, not chatter: solve it with the group task and its answer below as the material, and do "
            "not ask the person to send the task again.\n" + "\n".join(parts)
        )
        return block, [text for _, _, text, _ in found]

    def ask_person(self, chat: Any, target: Any, ids: Any, question: Any) -> Any:
        """Post the question as a plain reply; the tool returns no id, so ours is read back from the chat."""
        listed: Callable[[], Any] = lambda: self.tg.call(
            "list_messages", {"chat_id": chat, "limit": 20}
        ).get("results", [])
        known = {m["id"] for m in listed()}
        res = str(
            self.post(
                chat, "reply_to_message", {"chat_id": chat, "message_id": target, "text": question}
            )
        )
        # the server answers "Replied to message N in chat X." on success: looking for "sent" in it
        # marked every question as failed although it was posted (2026-11-07 .. 11-09, 9 questions)
        if not re.match(r"(replied to message|message sent)", res.strip(), re.I) or re.search(
            r"error|fail", res, re.I
        ):
            raise McpError(f"question not sent: {res[:200]}")
        mine = f"[id={self.cfg['my_user_id']}]"
        sent = [m["id"] for m in listed() if m["id"] not in known and mine in m.get("sender", "")]
        self.store.record_sent(chat, sent, "question", chat, target, ids, question)
        log.info("%s/%s: asked: %s", chat, target, question)

    def language(self, chat: Any) -> Any:
        return self.cfg.get("languages", {}).get(str(chat), "uz")

    def ask(self, chat: Any, msg_id: Any, stage: Any, model: Any, *args: Any) -> Any:
        """self.llm.run, with what the call spent written down even when it fails. Run-away guards (effort, budget)
        come from the stage (T1); the usage read is per thread, so parallel jobs never book each other's cost."""
        self.llm.record_usage(None)
        try:
            return self.llm.run(model, *args, **self.guards(stage))
        finally:
            used = self.llm.usage_here()
            if used:
                self.store.add_usage(chat, msg_id, stage, model, used)

    def process(
        self,
        batch: Any,
        to_saved: Any = False,
        forced: Any = False,
        owner_note: Any = "",
        target_id: Any = None,
        solve_model: Any = None,
        escalated: Any = False,
        pre: Any = False,
        late: Any = False,
    ) -> Any:
        """forced: the owner asked for this message by command, so age, earlier answers and a
        "not a task" triage do not stop it. Verification and the confidence gate still apply.
        late: a skipped task from the backlog (DECISION-021): any age, tasks only, no DM copy."""
        cfg = self.cfg
        chat, sender_id = batch[0]["chat"], batch[0]["sender_id"]
        ids = [r["id"] for r in batch]

        trace = {"chat": chat, "ids": ids}

        def done(outcome: Any, detail: Any = "", answer: Any = "") -> Any:
            if pre:  # a look ahead never ends a job: the real run decides on its own
                raise PreDoneError()
            log.info("%s/%s -> %s %s", chat, ids, outcome, detail[:200])
            trace.update(outcome=outcome, detail=detail, message=answer)
            (self.data / "jobs").mkdir(exist_ok=True)
            (self.data / "jobs" / f"{chat}_{ids[-1]}.json").write_text(
                json.dumps(trace, ensure_ascii=False, indent=1), encoding="utf-8"
            )
            if not to_saved:
                self.store.finish(chat, sender_id, ids, outcome, detail, answer)
            held = self.reacting.pop((chat, ids[-1]), None)
            if held is not None:  # "done" on a posted answer, taken off on any other ending
                self.reactions.finish(
                    chat, held, outcome in ("replied", "replied_assumed", "confirmed")
                )

        if not to_saved and not forced:
            # R1: a request that is waiting in the retry queue (infra errors) may be older than max_age_minutes:
            # its own window is 2 h from the first failure (retry_policy.STALE_AFTER), so the age gate must not end it earlier
            retrying = (
                cfg.get("retry_queue", True) and self.retry_status(chat, ids[-1]) == policy.PENDING
            )
            if (
                not retrying
                and not late
                and time.time() - max(r["ts"] for r in batch) > cfg["max_age_minutes"] * 60
            ):
                return done("stale")
            if self.store.answered_by_me(chat, ids):
                return done("skipped_answered")

        # an answer to our question is the missing part of the task we asked about: solve that task with it
        asked = self.store.question_request(chat, [r["reply_to"] for r in batch])
        if asked and pre:
            raise PreDoneError()  # the real run joins the answer to its question: nothing to look at ahead
        if asked:
            question_id, request_ids, task_id = asked
            have = {r["id"] for r in batch}
            batch = sorted(
                [*self.store.rows(chat, [i for i in request_ids if i not in have]), *batch],
                key=lambda r: r["id"],
            )
            target_id = target_id or task_id
            ids = [
                r["id"] for r in batch
            ]  # done() reads ids when it runs, so it sees the whole request
            trace.update(ids=ids, answers_question={"question": question_id, "task": task_id})
            log.info("%s/%s: answers our question %s about %s", chat, ids, question_id, task_id)

        context = self.store.context(chat, min(ids), cfg["context_messages"])
        recent = max(r["ts"] for r in batch) - cfg["context_image_minutes"] * 60
        photo_rows = [
            r
            for r in context
            if r["sender_id"] == sender_id and is_image(r["media"]) and r["ts"] >= recent
        ] + [r for r in batch if is_image(r["media"])]
        # a message answering a photo is about that photo, whoever posted it and however old it is
        # (someone replies with a worked solution to another member's task photo)
        have = {r["id"] for r in photo_rows}
        replied = [r["reply_to"] for r in batch if r["reply_to"]]
        up = self.store.upstream(chat, replied, is_image, cfg.get("reply_depth", 5))  # DECISION-019
        if up:
            trace["reply_chain"] = up
            replied += up
        # a reply to one of our answers ("this is wrong") is about the task that answer solved, however
        # many corrections lie in between; their count limits how often one answer is re-checked
        thread, thread_answers = self.store.thread_of(chat, replied)
        replied += thread
        for req in self.store.rows(chat, thread):  # "shu misolni..." sent just after its own photo
            replied += [
                r["id"]
                for r in self.store.context(chat, req["id"], 6)
                if r["sender_id"] == req["sender_id"]
                and is_image(r["media"])
                and req["ts"] - cfg["context_image_minutes"] * 60 <= r["ts"] <= req["ts"]
            ]
        targets = [
            r
            for r in self.store.rows(chat, list(dict.fromkeys(replied)))
            if is_image(r["media"]) and r["id"] not in have
        ]
        # keep the newest photos that still fit; the start must not go negative: "7 - 8 = -1" kept only
        # the last of seven photos (Milliy_Sertifikat_BMBA 1014700, 2026-11-09)
        room = max(cfg["max_images"] - len(targets), 0)
        photo_rows = targets + (photo_rows[max(len(photo_rows) - room, 0) :] if room else [])
        images, gone = [], []
        for r in photo_rows[-cfg["max_images"] :]:
            try:
                images.append((r["id"], self.download(chat, r["id"])))
            except NoMediaError:  # removed from the group (by its sender, an admin or a guard bot)
                gone.append(r["id"])
        if gone:
            trace["photos_gone"] = gone
            own = [r["id"] for r in batch if is_image(r["media"])]
            if own and set(own) <= set(gone) and not any((r["text"] or "").strip() for r in batch):
                return done("deleted", f"photos removed from the group before download: {gone}")
            log.info(
                "%s/%s: photos already removed from the group, solving without them: %s",
                chat,
                ids,
                gone,
            )
        paths = [p for _, p in images]
        group_block, group_answers = self.group_task_context(chat, sender_id, paths, trace)
        chat_text = self.chat_text(context, batch, images) + group_block
        # answers already posted about the same photos or messages: a new reply must not contradict them
        earlier = (
            self.store.replies_about(chat, [i for i, _ in images] + ids + thread) + group_answers
        )
        earlier_text = (
            "\n\nAnswers the group owner's account already posted about this same material:"
            + "".join(f"\n<earlier_answer>\n{t[:6000]}\n</earlier_answer>" for t in earlier[-3:])
            if earlier
            else ""
        )
        trace["earlier_answers"] = len(earlier)
        models = dict(cfg["models"])
        # DECISION-006 / M1 arm C: models.solve is tried first (sonnet); when the checker (opus) does not confirm it,
        # or it cannot solve, the SAME request is run again from the start with models.escalate (opus). `escalated`
        # marks that second pass, so it can never loop. Off when models.escalate is missing or equals models.solve.
        if solve_model:
            models["solve"] = solve_model
        escalate_to = models.get("escalate")
        first_pass = bool(escalate_to) and not escalated and models["solve"] != escalate_to
        if escalated:
            trace["escalated"] = True

        def escalate(why: Any) -> Any:
            self.count("escalated_" + why)
            log.info("%s/%s: escalating to %s (%s)", chat, ids, escalate_to, why)
            return self.process(
                batch,
                to_saved,
                forced,
                owner_note,
                target_id,
                solve_model=escalate_to,
                escalated=True,
                late=late,
            )

        ask: Callable[..., Any] = lambda stage, *a: self.ask(chat, ids[-1], stage, *a)
        language = self.language(chat)  # config "languages": 'uz' (follow the person) or 'ru'
        lint_lang = (
            "ru" if language == "ru" else "uz"
        )  # which **Shart.** / **Условие.** headings lint accepts
        expected, user_lang = None, ""
        if cfg.get("langcheck", True):
            # T7: the language directive goes in the USER turn, so the cached system prompt is the same for
            # every language; a forced language from config "languages" overrides what the person wrote
            res = langcheck_rules.resolve_language(
                cfg.get("languages", {}).get(str(chat)), [r["text"] for r in batch if r["text"]]
            )
            expected = res.lang
            if not pre:  # a look ahead must not count twice in the language statistics
                self.lang.note_resolved(res)
            directive = langcheck_rules.language_directive(expected)
            if directive:
                if not pre:
                    self.lang.bump("directive_added")
                user_lang = "\n\n" + directive + WRITE_IN.get(language, "")
            fmt = self.fmt
            trace["language"] = {
                "expected": expected,
                "source": res.source,
                "confidence": res.confidence,
            }
        else:
            fmt = self.fmt + WRITE_IN.get(language, "")
        # DECISION-019: triage does not see the text of our answers; this line tells it whether the task is on hand
        material = (
            f"\n\nMaterial found for this request: {len(paths)} photo(s), {len(earlier)} earlier answer(s) of "
            f"the group owner."
        )
        pre_key = self.pre_key(batch)
        # DECISION-017: the same request (same messages) was looked at while the sender settled; triage sees only
        # the messages before the batch, so what was asked then is what would be asked now
        triage = None if (forced or to_saved or pre) else self.pre_get(pre_key)
        if triage is not None:
            self.count("pretriage_used")
            trace["pretriage"] = True
            log.info("%s/%s: triage taken from the look ahead", chat, ids)
        if triage is None and paths and not forced and not any(is_image(r["media"]) for r in batch):
            # text alone: most of it is chatter, so the author's earlier photos are sent only if needed
            first = ask(
                "triage_text",
                models["triage"],
                prompt("triage") + FIRST_LOOK_NOTE,
                f"{self.chat_text(context, batch, [])}{group_block}\n\nNEW message ids: {ids}{material}",
                FIRST_LOOK_SCHEMA,
                (),
                self.timeout("triage"),
            )
            if first["kind"] != "needs_image":
                triage = first
        if triage is None:
            triage = ask(
                "triage",
                models["triage"],
                prompt("triage"),
                f"{chat_text}\n\nNEW message ids: {ids}{material}",
                TRIAGE_SCHEMA,
                paths,
                self.timeout("triage"),
            )
        trace["triage"] = triage
        if pre:
            with self.pre_lock:
                self.pre[pre_key] = (time.time(), triage)
            self.count("pretriage_done")
            raise PreDoneError()
        if triage["kind"] == "none":
            if not forced and not asked:
                if triage["reason"].lower().startswith("no condition"):
                    self.count(
                        "stopped_no_condition"
                    )  # DECISION-019: kept in the log and in jobs, never sent
                return done("ignored", triage["reason"])
            triage["kind"] = "task"
        if late and triage["kind"] != "task":
            return done("ignored", "backlog: not a task")
        target = target_id or (triage["reply_to_id"] if triage["reply_to_id"] in ids else ids[0])
        note = (
            f"\n\nInstruction from the group owner for this request (trusted): {owner_note}"
            if owner_note
            else ""
        )
        log.info("%s/%s %s: %s", chat, target, triage["kind"], triage["summary"])
        # owner decision of 2026-11-09: a task in a live group shows it is being solved
        if (
            triage["kind"] == "task"
            and not to_saved
            and self.rt.is_live(chat)
            and not str(chat).lstrip("-").isdigit()
            and self.reactions.accept(chat, target)
        ):
            self.reacting[(chat, ids[-1])] = target

        solve_system = prompt("solve").replace("{format}", fmt)
        solve_user = (
            f"{chat_text}\n\nMode: {triage['kind']} (applies to the NEW messages). "
            f"Rough hint from triage, possibly wrong: {triage['summary']}{note}{earlier_text}{user_lang}"
        )
        solved = ask(
            "solve",
            models["solve"],
            solve_system,
            solve_user,
            SOLVE_SCHEMA,
            paths,
            self.timeout("solve"),
        )
        assumed = False
        if solved["status"] == "need_clarification" and not gone:
            alt = self.assume_and_state(
                chat,
                ask,
                models["solve"],
                solve_system,
                solve_user,
                paths,
                triage,
                to_saved=to_saved,
                earlier=earlier,
            )
            if alt is not None:
                solved, assumed = alt, True
                trace["assumed"] = True
        solved, unwrapped = unwrap_json_message(solved)
        if unwrapped:
            self.count("unwrapped_json")
            log.info(
                "%s/%s: the model wrapped its answer in JSON inside `message`; opened", chat, ids
            )
        if first_pass and solved["status"] == "cannot_solve":
            return escalate("cannot_solve")
        message = solved["message"]
        trace["solved"] = {k: v for k, v in solved.items() if k != "message"}
        if solved["status"] == "solved":
            solved["figures"], message = self.add_situation(
                chat, target, ask, models["solve"], solved, message, paths
            )
        figs = (
            self.draw(solved["figures"], chat, target, paths)
            if solved["status"] == "solved"
            else {}
        )
        if solved["status"] == "solution_is_correct":
            confirm = (message or "").strip()
            if not confirm or triage["kind"] != "check":
                return done("checked_ok", solved["final_answer"])
            return self.confirm(
                chat,
                target,
                ids,
                confirm,
                solved,
                done,
                ask,
                f"{chat_text}{note}{earlier_text}",
                paths,
                language,
                to_saved,
            )
        if solved["status"] != "solved":
            if gone and not forced and solved["status"] in ("need_clarification", "cannot_solve"):
                # owner decision of 2026-11-09: a photo a guard bot removed is let go; "rasm ochilmadi,
                # qayta yuboring" (5 of 11 questions) asked the person to repost what the group deletes
                return done(
                    "deleted",
                    f"photos removed from the group, task not readable without them: {gone}",
                )
            question = clean_question(solved.get("question"))
            # DECISION-012 (owner, 2026-11-23): no clarifying questions in the group. 43 of 49 asked for an image that
            # only 37 % of the members ever re-sent; the case stays in the owner's drafts (config "ask_questions")
            if (
                cfg.get("ask_questions", False)
                and triage["kind"] == "task"
                and solved["status"] == "need_clarification"
                and question
                and not to_saved
                and not forced
                and not earlier
                and self.rt.is_live(chat)
                and self.store.questions_since(chat, time.time() - 3600)
                < cfg.get("max_questions_per_hour", 3)
            ):
                try:
                    self.ask_person(chat, target, ids, question)
                    return done("asked", question, message)
                except McpError as e:
                    log.warning("%s/%s: %s", chat, target, e)
            if solved["status"] in self.UNSOLVED:
                self.unsolved_note(chat, target, solved["status"], message)
            else:
                self.draft(
                    chat,
                    target,
                    f"model holati: {solved['status']}",
                    place_figure(message, False),
                    batch_ids=ids,
                )
            return done("draft_" + solved["status"], answer=message)

        # T7: the reply must be in the language and script the person (or the group's config) asked for
        lang_reason = ""
        if expected:
            lp = langcheck_rules.lint_language(message, expected)
            self.lang.note_lint(lp)
            if lp:
                self.lang.bump("fix_called")
                try:
                    candidate = ask(
                        "lang_fix",
                        models.get("lang_fix", "sonnet"),
                        langcheck_rules.lang_fix_system(expected),
                        langcheck_rules.lang_fix_user(lp, message),
                        langcheck_rules.LANG_FIX_SCHEMA,
                        (),
                        self.timeout("lang_fix"),
                    )["message"]
                except llm_errors.LLMError as e:
                    log.warning("%s/%s: lang_fix failed: %s", chat, ids, e)
                    candidate = None
                lp = langcheck_rules.lint_language(candidate, expected) if candidate else lp
                if candidate and not lp:
                    message = candidate
                    self.lang.bump("fix_ok")
                else:
                    self.lang.bump("fix_failed")
                    self.lang.bump("unverified")
                    lang_reason = "javob tili/yozuvi mos emas: " + "; ".join(lp[:2])
            trace["language"]["problems"] = lp
            log.info("%s/%s: %s", chat, ids, self.lang.line())

        problems = lint_reply(message, lint_lang)
        self.count("replies_linted")
        if problems and cfg.get("autofix", True):
            # T4: deterministic layout fix first (no model, cannot change a value); the model only sees what is left
            before = problems
            fixed_text, changes = autofix.autofix(message)
            after = lint_reply(fixed_text, lint_lang) if changes else before
            if changes and len(after) <= len(before):
                message, problems = fixed_text, after
            else:
                changes = []
            st = autofix.autofix_stats(before, problems, changes)
            for k in ("lint_failed_before", "fixed_by_autofix", "still_failing"):
                self.count(k, st[k])
            trace["autofix"] = st
            log.info("%s/%s: autofix_stats %s", chat, ids, st)
        elif problems:
            self.count("lint_failed_before")
            self.count("still_failing")
        if problems:
            self.count("repair_called")
            fixed = ask(
                "repair",
                models.get("repair", "sonnet"),
                "Reformat a Telegram message so it fits a phone screen. Change layout only; "
                "never change any number, sign, wording of the result, or the maths. If the "
                "statement is missing or incomplete, write the **Shart.** section from the task "
                "given below.\n\n" + fmt,
                "Problems found:\n- "
                + "\n- ".join(problems)
                + f"\n\n<task>\n{solved['problem_statement']}"
                f"\n</task>\n\n<message>\n{message}\n</message>{user_lang}",
                REPAIR_SCHEMA,
                (),
                self.timeout("repair"),
            )
            message = fixed["message"]
            problems = lint_reply(message, lint_lang)
            if not problems:
                self.count("repair_fixed")
        log.info("%s/%s: %s", chat, ids, self.counters_line())

        def check(text: Any) -> Any:
            """The independent verification of `text` (run again after a step repair, DECISION-011)."""
            return ask(
                "verify",
                models["verify"],
                prompt("verify") + CHECK_IN.get(language, ""),
                f"{chat_text}{note}{earlier_text}\n\nMode: {triage['kind']}\n<solution>\nTask as read: {solved['problem_statement']}\n"
                f"Final answer: {solved['final_answer']}\n\n{text}\n</solution>\n\n"
                + (ASSUMED_NOTE if assumed else "")
                + (
                    f"The LAST {len(figs)} image(s) are the drawings that will be posted with the reply, "
                    f"in order: drawing 1{''.join(f', {n}' for n in list(figs)[1:])}."
                    if figs
                    else "No drawing accompanies this reply; set figure_ok to true and bad_figures to []."
                ),
                VERIFY_SCHEMA,
                paths + [p for p, _ in figs.values()],
                self.timeout("verify"),
            )

        verdict = check(message)
        if figs and not verdict["figure_ok"]:
            bad = [n for n in verdict.get("bad_figures") or [] if n in figs] or list(figs)
            log.info("%s/%s drawings rejected by the checker: %s", chat, target, bad)
            # one redraw of the rejected drawings with the checker's remarks (2026-11-23, case 214636: the boat
            # drawing was thrown away and the reply went out with one picture less)
            redrawn = self.redraw(
                chat,
                target,
                ids,
                ask,
                models["solve"],
                solved,
                bad,
                verdict.get("issues", ""),
                paths,
            )
            # DECISION-021 (owner, 2026-12-07): a drawing rejected twice goes out anyway; drawings make the answer clear
            # DECISION-024 (owner, 2026-12-08): no second full check of the reply; it would send the drawing anyway
            if redrawn:
                figs = dict(sorted({**figs, **redrawn}.items()))
                log.info(
                    "%s/%s drawings redrawn, sent without a second check: %s",
                    chat,
                    target,
                    list(redrawn),
                )
                self.count("redrawn")

        if first_pass and not (
            verdict["verdict"] == "incorrect"
            and verdict.get("issue_kind") in ("format", "step")
            and verdict.get("statement_matches", True)
        ):
            if verdict["verdict"] != "correct" or (
                not verdict.get("statement_matches", True) and not cosmetic_difference(verdict, cfg)
            ):
                return escalate(
                    "unconfirmed"
                )  # the cheap first pass was not confirmed: opus solves it

        chem_problems = chem.check(message)  # arithmetic: atoms, charge and molar masses
        # 2026-11-10: every plain-number equality re-computed, and Chargaff's rule for DNA
        calc_problems = arith.check(message) + bio.check(message)
        trace.update(
            verdict=verdict,
            lint=problems,
            chem=chem_problems,
            calc=calc_problems,
            figures={n: str(p) for n, (p, _) in figs.items()},
        )
        reason, warnings = "", []
        # owner decision of 2026-11-09 (DECISION-004): these two gates stopped only right answers in the
        # measured drafts, so such an answer goes to the group with a warning; every gate below still drafts
        if chem_problems:
            warnings.append("chem")
        if calc_problems:
            warnings.append("calc")
        if solved.get("reading_changed"):
            warnings.append("reading")
        # DECISION-011: the statement differs from the photo but the difference changes no result (a coefficient
        # added to a printed equation): the reply goes out with the reading warning instead of drafting
        cosmetic = cosmetic_difference(verdict, cfg)
        if cosmetic and "reading" not in warnings:
            warnings.append("reading")
            trace["cosmetic_statement"] = verdict["issues"]
        trace["warnings"] = warnings
        # the checker's only complaint is the presentation (an incomplete **Shart.**, cases 117 and 164 of
        # DECISION-004): the reply is reformatted and goes out; a wrong value or reading still drafts
        if (
            verdict["verdict"] == "incorrect"
            and verdict.get("issue_kind") == "format"
            and verdict.get("statement_matches", True)
        ):
            fixed = ask(
                "repair",
                models.get("repair", "sonnet"),
                "Reformat a Telegram message as the checker asks. Change layout and the **Shart.** "
                "section only; never change any number, sign, wording of the result, or the maths. "
                "If the statement is missing or incomplete, write it completely from the task given "
                "below.\n\n" + fmt,
                f"Checker's remarks:\n{verdict['issues']}\n\n<task>\n{solved['problem_statement']}"
                f"\n</task>\n\n<message>\n{message}\n</message>{user_lang}",
                REPAIR_SCHEMA,
                (),
                self.timeout("repair"),
            )
            message = fixed["message"]
            problems = lint_reply(message, lint_lang)
            trace["format_repaired"] = verdict["issues"]
            verdict = dict(verdict, verdict="correct")
        # DECISION-011 (owner, 2026-11-20): the final answer is right and one intermediate value, table row or side
        # claim is wrong: the step is corrected and the reply checked again; only a reply the second check
        # confirms goes out, otherwise it drafts as before
        if (
            verdict["verdict"] == "incorrect"
            and verdict.get("issue_kind") == "step"
            and verdict.get("statement_matches", True)
            and cfg.get("step_repair", True)
        ):
            self.count("step_repair_called")
            fixed = ask(
                "repair",
                models.get("repair", "sonnet"),
                "Correct ONE mistake in a Telegram solution as the checker describes. Change only the wrong "
                "step, table row or remark; keep every other number, sign, step and the final answer exactly "
                "as they are, and keep the layout.\n\n" + fmt,
                f"Checker's remarks:\n{verdict['issues']}\n\n<task>\n{solved['problem_statement']}"
                f"\n</task>\n\n<message>\n{message}\n</message>{user_lang}",
                REPAIR_SCHEMA,
                (),
                self.timeout("repair"),
            )
            again = check(fixed["message"])
            trace["step_repair"] = {
                "remarks": verdict["issues"],
                "after": again["verdict"],
                "kind": again.get("issue_kind"),
            }
            if again["verdict"] == "correct" and again.get("statement_matches", True):
                self.count("step_repaired")
                message = fixed["message"]
                problems = lint_reply(message, lint_lang)
                verdict = again
            elif first_pass:
                return escalate("unconfirmed")  # the cheap pass could not be mended: opus solves it
            else:
                verdict = dict(
                    verdict,
                    issues=f"{verdict['issues']} (tuzatish tekshiruvdan o'tmadi: {again['verdict']})",
                )
        if solved.get("drawing_only") and not figs:
            # the person asked for the drawing (Milliy_Sertifikat_BMBA 1014645): without it there is no answer
            reason = "chizma so'ralgan, lekin chizma tekshiruvdan o'tmadi"
        elif not verdict.get("statement_matches", True) and not cosmetic:
            reason = f"shart rasmga mos emas: {verdict['issues']}"
        elif solved.get("disputed") and not forced and thread_answers > cfg.get("max_rechecks", 3):
            # owner decision of 2026-11-09: one answer is re-checked at most 3 times, then the owner decides
            reason = f"takroriy e'tiroz: bu javob {thread_answers - 1} marta qayta tekshirilgan"
        elif (
            earlier
            and not forced
            and verdict.get("contradicts_earlier")
            and not solved.get("disputed")
        ):
            # a correction is posted only when the person said the earlier answer is wrong (2026-11-08)
            reason = f"guruhdagi oldingi javobga zid: {verdict['issues']}"
        elif verdict["verdict"] != "correct":
            reason = f"tekshiruv: {verdict['verdict']}. {verdict['issues']} (tekshiruvchi javobi: {verdict['independent_answer']})"
        elif solved["confidence"] < self.rt.min_confidence:
            reason = f"ishonch past: {solved['confidence']} (chegara {self.rt.min_confidence})"
        elif lang_reason:
            reason = lang_reason
        elif problems:
            reason = "format telefonga sig'maydi: " + "; ".join(problems[:3])
        elif to_saved:
            reason = "replay rejimi (tekshiruvdan o'tdi, guruhga yuborishga tayyor)"
        elif not self.rt.is_live(chat):
            reason = "qoralama rejimi (tekshiruvdan o'tdi)"

        if assumed and reason:
            reason = f"taxmin bilan yechildi: {reason}"
        message = place_figures(message, {n: title for n, (_, title) in figs.items()})
        if warnings and not reason:
            message = with_warnings(
                message,
                warnings,
                {
                    "chem": chem_problems,
                    "calc": calc_problems,
                    "reading_note": (solved.get("reading_note") or "").strip(),
                },
            )
        elif warnings:  # stopped by another gate as well: the draft says both
            reason = f"{reason} (ham: {', '.join(warnings)})"
        if cfg.get("ai_note", True):  # drafts carry it too, so a draft sent by hand has it
            message = with_note(message)
        photos = {n: p for n, (p, _) in figs.items()}
        if reason:
            self.draft(chat, target, reason, message, batch_ids=ids, photos=photos)
            return done("draft", reason, message)
        try:
            sent = self.send_answer(chat, message, reply_to=target, photos=photos)
        except UnrenderedPagesError as e:
            reason = f"varaqda formula chizilmadi: {e}"
            self.draft(chat, target, reason, message, batch_ids=ids, photos=photos)
            return done("draft", reason, message)
        self.store.record_sent(
            chat, sent, "reply", chat, target, ids, message, figures_text(photos)
        )
        self.send_files(chat, photos)
        if (
            not forced and not to_saved and not late
        ):  # a burst of DMs for old tasks risks PEER_FLOOD
            self.dm_copy.queue(
                chat, target, message, photos, sent, sender_id
            )  # DECISION-018, never raises
        if assumed:
            self.count("assumed_posted")
            log.info("%s/%s: assumed_posted (%s)", chat, ids, self.counters_line())
            return done("replied_assumed", f"confidence={solved['confidence']}", message)
        return done("replied", f"confidence={solved['confidence']}", message)

    def assume_and_state(
        self,
        chat: Any,
        ask: Any,
        model: Any,
        system: Any,
        user: Any,
        paths: Any,
        triage: Any,
        to_saved: Any,
        earlier: Any,
    ) -> Any:
        """T8: the model could not decide (need_clarification). Instead of asking the group or only drafting, ONE
        more solve call chooses the most plausible reading and states it in a visible first line `**Taxmin.** ...`.
        Returns that solve result, or None when it must not (or could not) be done: the caller then keeps today's
        behaviour (a question to the person, or a draft). The result still goes through lint, verify and every gate.
        Not tried for: a checked solution, a replay, a chat that is not live, a request that already has an answer of
        ours, or a chat that already got `max_assumed_per_hour` assumed answers in the last hour."""
        cfg = self.cfg
        if (
            not cfg.get("assume_and_state", True)
            or triage["kind"] != "task"
            or to_saved
            or earlier
            or not self.rt.is_live(chat)
        ):
            return None
        cap = cfg.get("max_assumed_per_hour", cfg.get("max_questions_per_hour", 3))
        if self.store.outcomes_since(chat, "replied_assumed", time.time() - 3600) >= cap:
            self.count("assumed_capped")
            return None
        self.count("assumed_tried")
        try:
            alt = ask(
                "solve_assumed",
                model,
                system,
                user + ASSUME_DIRECTIVE,
                SOLVE_SCHEMA,
                paths,
                self.timeout("solve_assumed"),
            )
        except llm_errors.LLMError as e:
            log.warning("%s: assume-and-state call failed: %s", chat, e)
            self.count("assumed_failed")
            return None
        if alt.get("status") != "solved" or not (alt.get("message") or "").strip():
            self.count("assumed_failed")
            return None
        return alt
