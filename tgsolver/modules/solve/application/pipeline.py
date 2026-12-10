"""Answering one batch: the pipeline from context to reply, draft or question."""

import json
import logging
import re
import time
from datetime import datetime
from typing import Any

from tgsolver.modules.runtime.application.state import ServiceState
from tgsolver.modules.solve.application import delivery, intake, solving
from tgsolver.modules.solve.application.answers import (
    chain_only,
    with_situation,
)
from tgsolver.modules.solve.application.contracts import (
    ASSUME_DIRECTIVE,
    DEFAULT_BUDGET,
    DEFAULT_EFFORT,
    MAX_FIGURES,
    SITUATION_SCHEMA,
    SITUATION_SYSTEM,
    SOLVE_SCHEMA,
)
from tgsolver.modules.solve.application.job import Job
from tgsolver.modules.solve.application.prompts import prompt
from tgsolver.modules.solve.domain import llm_errors
from tgsolver.modules.telegram.domain.mcp_protocol import McpError
from tgsolver.shared import i18n

log = logging.getLogger("tgsolver")


class ProcessMixin(ServiceState):
    """Answering one batch: the pipeline from context to reply, draft or question."""

    def guards(self, stage: Any) -> Any:
        """{'effort':..., 'max_budget_usd':...} for self.llm.run, by stage; {} when config
        "llm_guards" is false."""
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
        """DECISION-025 (owner, 2026-12-08): when every drawing is a chain of computing steps, one
        call asks for the drawing of each problem's situation, put before its chains. Returns
        (figure specs, message), unchanged when the drawings already show the situation, there
        is no room, or the call fails (the chains still go out)."""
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
                f"<task>\n{solved['problem_statement']}\n</task>\n\n"
                f"<solution>\n{message}\n</solution>\n\n"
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
        """Owner decision of 2026-11-17: "cannot solve" and "needs clarification" are not answers.
        They used to be posted as drafts, so 8 of the 12 drafts in the owner's drafts group were
        "there is no task here" (one of them empty) and `.send` would have posted such an
        explanation in a group. The owner gets one short notice instead; nothing is stored as a
        draft, so there is nothing for `.send` to post."""
        dm = str(chat).lstrip("-").isdigit()
        link = (
            f"tg://openmessage?user_id={chat}&message_id={msg_id}"
            if dm
            else f"https://t.me/{chat}/{msg_id}"
        )
        excerpt = " ".join((text or "").split())
        excerpt = excerpt[:300] + ("…" if len(excerpt) > 300 else "")
        # U+2139: the information sign
        note = f"\u2139️ **{'lichka' if dm else chat}** · {self.UNSOLVED.get(status, status)}"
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
        """For a private chat: the person's task answered in a group in the last
        `dm_group_context_hours` (24), as text for the prompts, its photo appended to `paths`
        when there is room, and the answer texts for the contradiction check. ("", []) for a
        group or when there is none."""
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
        # first wording (2026-11-11 replay of 8860264905/1789022): "a question that brings no task
        # of its own" made triage call her question chatter and ignore it, so it now says plainly
        # that it is a task
        block = (
            "\n\nThis person also posted a task in a group, and the group owner's account "
            "answered it there. "
            'A question in this private chat about that task (a step, a number, "is it X?") IS a '
            "task to answer, not chatter: solve it with the group task and its answer below as the "
            "material, and do not ask the person to send the task again.\n" + "\n".join(parts)
        )
        return block, [text for _, _, text, _ in found]

    def ask_person(self, chat: Any, target: Any, ids: Any, question: Any) -> Any:
        """Post the question as a plain reply; the tool returns no id, so ours is read back from
        the chat."""

        def listed() -> Any:
            return self.tg.call("list_messages", {"chat_id": chat, "limit": 20}).get("results", [])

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
        """self.llm.run, with what the call spent written down even when it fails. Run-away guards
        (effort, budget) come from the stage (T1); the usage read is per thread, so parallel
        jobs never book each other's cost."""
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
        job = Job(
            self,
            batch,
            to_saved,
            forced,
            owner_note,
            target_id,
            solve_model,
            escalated,
            pre,
            late,
        )
        if intake.gates(job) is None:
            return None
        material = intake.gather(job)
        if material is None:
            return None
        setup = intake.set_up(job)
        triaged = intake.sort_out(job, material, setup)
        if triaged is None:
            return None
        reply = solving.solve(job, material, setup, triaged)
        if reply is None:
            return job.returned
        reply = solving.polish(job, setup, reply)
        reply = solving.verify(job, material, setup, triaged, reply)
        if reply is None:
            return job.returned
        reason = delivery.decide(job, material, reply)
        delivery.deliver(job, triaged.target, reply, reason)
        return None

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
        """T8: the model could not decide (need_clarification). Instead of asking the group or only
        drafting, ONE more solve call chooses the most plausible reading and states it in a
        visible first line `**Taxmin.** ...`. Returns that solve result, or None when it must
        not (or could not) be done: the caller then keeps today's behaviour (a question to the
        person, or a draft). The result still goes through lint, verify and every gate. Not
        tried for: a checked solution, a replay, a chat that is not live, a request that already
        has an answer of ours, or a chat that already got `max_assumed_per_hour` assumed answers
        in the last hour."""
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
