"""The middle stages of a job: solve, polish and verify.

A stage returns None when it ended the job (what the job returns is then in job.returned), otherwise
the reply as it stands after the stage.
"""

import logging
import time
from dataclasses import dataclass, field, replace
from typing import Any

from tgsolver.modules.checks.domain import arith, autofix, bio, chem
from tgsolver.modules.checks.domain.lint import lint_reply, place_figure
from tgsolver.modules.solve.application.answers import (
    clean_question,
    cosmetic_difference,
    unwrap_json_message,
)
from tgsolver.modules.solve.application.contracts import (
    ASSUMED_NOTE,
    CHECK_IN,
    REPAIR_SCHEMA,
    SOLVE_SCHEMA,
    VERIFY_SCHEMA,
)
from tgsolver.modules.solve.application.intake import Material, Setup, Triaged
from tgsolver.modules.solve.application.job import Job
from tgsolver.modules.solve.application.prompts import prompt
from tgsolver.modules.solve.domain import langcheck_rules, llm_errors
from tgsolver.modules.solve.domain.decision import reply_warnings
from tgsolver.modules.telegram.domain.mcp_protocol import McpError

log = logging.getLogger("tgsolver")


@dataclass(frozen=True)
class Reply:
    """The answer on its way to the group; each stage returns a new one."""

    solved: dict[str, Any]
    message: str
    figs: dict[Any, Any]  # number -> (picture, title)
    assumed: bool
    # set by polish
    problems: list[Any] = field(default_factory=list)
    lang_reason: str = ""
    # set by verify
    verdict: dict[str, Any] = field(default_factory=dict)
    chem: list[Any] = field(default_factory=list)
    calc: list[Any] = field(default_factory=list)
    cosmetic: bool = False
    warnings: list[str] = field(default_factory=list)


def solve(job: Job, material: Material, setup: Setup, triaged: Triaged) -> Reply | None:
    """The solution with its drawings. A confirmation, a question and an unsolved task end here."""
    svc, chat, ids, paths = job.svc, job.chat, job.ids, material.paths
    triage, target, model = triaged.triage, triaged.target, setup.models["solve"]
    system = prompt("solve").replace("{format}", setup.fmt)
    user = (
        f"{material.chat_text}\n\nMode: {triage['kind']} (applies to the NEW messages). "
        f"Rough hint from triage, possibly wrong: {triage['summary']}"
        f"{triaged.note}{material.earlier_text}{setup.user_lang}"
    )
    solved = job.ask("solve", model, system, user, SOLVE_SCHEMA, paths, svc.timeout("solve"))
    assumed = False
    if solved["status"] == "need_clarification" and not material.gone:
        alt = svc.assume_and_state(
            chat,
            job.ask,
            model,
            system,
            user,
            paths,
            triage,
            to_saved=job.to_saved,
            earlier=material.earlier,
        )
        if alt is not None:
            solved, assumed = alt, True
            job.trace["assumed"] = True
    solved, unwrapped = unwrap_json_message(solved)
    if unwrapped:
        svc.count("unwrapped_json")
        log.info("%s/%s: the model wrapped its answer in JSON inside `message`; opened", chat, ids)
    if setup.first_pass and solved["status"] == "cannot_solve":
        job.returned = job.escalate("cannot_solve")
        return None
    message = solved["message"]
    job.trace["solved"] = {k: v for k, v in solved.items() if k != "message"}
    if solved["status"] == "solution_is_correct":
        confirm = (message or "").strip()
        if not confirm or triage["kind"] != "check":
            job.done("checked_ok", solved["final_answer"])
            return None
        job.returned = svc.confirm(
            chat,
            target,
            ids,
            confirm,
            solved,
            job.done,
            job.ask,
            f"{material.chat_text}{triaged.note}{material.earlier_text}",
            paths,
            setup.language,
            job.to_saved,
        )
        return None
    if solved["status"] != "solved":
        end_unsolved(job, material, triaged, solved)
        return None
    solved["figures"], message = svc.add_situation(
        chat, target, job.ask, model, solved, message, paths
    )
    figs = svc.draw(solved["figures"], chat, target, paths)
    return Reply(solved, message, figs, assumed)


def end_unsolved(job: Job, material: Material, triaged: Triaged, solved: dict[str, Any]) -> None:
    """No solution: let it go, ask the person, or tell the owner."""
    svc, cfg, chat, ids = job.svc, job.svc.cfg, job.chat, job.ids
    status, message, target = solved["status"], solved["message"], triaged.target
    if material.gone and not job.forced and status in ("need_clarification", "cannot_solve"):
        # owner decision of 2026-11-09: a photo a guard bot removed is let go; "rasm ochilmadi,
        # qayta yuboring" (5 of 11 questions) asked the person to repost what the group deletes
        job.done(
            "deleted",
            f"photos removed from the group, task not readable without them: {material.gone}",
        )
        return
    question = clean_question(solved.get("question"))
    # DECISION-012 (owner, 2026-11-23): no clarifying questions in the group. 43 of 49 asked for an
    # image that only 37 % of the members ever re-sent; the case stays in the owner's drafts (config
    # "ask_questions")
    if (
        cfg.get("ask_questions", False)
        and triaged.triage["kind"] == "task"
        and status == "need_clarification"
        and question
        and not job.to_saved
        and not job.forced
        and not material.earlier
        and svc.rt.is_live(chat)
        and svc.store.questions_since(chat, time.time() - 3600)
        < cfg.get("max_questions_per_hour", 3)
    ):
        try:
            svc.ask_person(chat, target, ids, question)
            job.done("asked", question, message)
            return
        except McpError as e:
            log.warning("%s/%s: %s", chat, target, e)
    if status in svc.UNSOLVED:
        svc.unsolved_note(chat, target, status, message)
    else:
        svc.draft(
            chat,
            target,
            f"model holati: {status}",
            place_figure(message, False),
            batch_ids=ids,
        )
    job.done("draft_" + status, answer=message)


def polish(job: Job, setup: Setup, reply: Reply) -> Reply:
    """The language the person wrote in, then the layout for a phone."""
    message, lang_reason = fix_language(job, setup, reply.message)
    message, problems = fix_layout(job, setup, reply.solved, message)
    log.info("%s/%s: %s", job.chat, job.ids, job.svc.counters_line())
    return replace(reply, message=message, problems=problems, lang_reason=lang_reason)


def fix_language(job: Job, setup: Setup, message: str) -> tuple[str, str]:
    """T7: the reply must be in the language and script the person (or the group's config) asked
    for. Returns the message and why it must stay a draft ("" when the language is right)."""
    svc, expected, reason = job.svc, setup.expected, ""
    if not expected:
        return message, reason
    lp = langcheck_rules.lint_language(message, expected)
    svc.lang.note_lint(lp)
    if lp:
        svc.lang.bump("fix_called")
        try:
            candidate = job.ask(
                "lang_fix",
                setup.models.get("lang_fix", "sonnet"),
                langcheck_rules.lang_fix_system(expected),
                langcheck_rules.lang_fix_user(lp, message),
                langcheck_rules.LANG_FIX_SCHEMA,
                (),
                svc.timeout("lang_fix"),
            )["message"]
        except llm_errors.LLMError as e:
            log.warning("%s/%s: lang_fix failed: %s", job.chat, job.ids, e)
            candidate = None
        lp = langcheck_rules.lint_language(candidate, expected) if candidate else lp
        if candidate and not lp:
            message = candidate
            svc.lang.bump("fix_ok")
        else:
            svc.lang.bump("fix_failed")
            svc.lang.bump("unverified")
            reason = "javob tili/yozuvi mos emas: " + "; ".join(lp[:2])
    job.trace["language"]["problems"] = lp
    log.info("%s/%s: %s", job.chat, job.ids, svc.lang.line())
    return message, reason


def fix_layout(
    job: Job, setup: Setup, solved: dict[str, Any], message: str
) -> tuple[str, list[Any]]:
    """Lint, the deterministic fix, then one model repair. Returns the message and what is left."""
    svc = job.svc
    problems = lint_reply(message, setup.lint_lang)
    svc.count("replies_linted")
    if problems and svc.cfg.get("autofix", True):
        # T4: deterministic layout fix first (no model, cannot change a value); the model only sees
        # what is left
        before = problems
        fixed_text, changes = autofix.autofix(message)
        after = lint_reply(fixed_text, setup.lint_lang) if changes else before
        if changes and len(after) <= len(before):
            message, problems = fixed_text, after
        else:
            changes = []
        st = autofix.autofix_stats(before, problems, changes)
        for k in ("lint_failed_before", "fixed_by_autofix", "still_failing"):
            svc.count(k, st[k])
        job.trace["autofix"] = st
        log.info("%s/%s: autofix_stats %s", job.chat, job.ids, st)
    elif problems:
        svc.count("lint_failed_before")
        svc.count("still_failing")
    if problems:
        svc.count("repair_called")
        message = repair(
            job,
            setup,
            solved,
            message,
            "Reformat a Telegram message so it fits a phone screen. Change layout only; "
            "never change any number, sign, wording of the result, or the maths. If the "
            "statement is missing or incomplete, write the **Shart.** section from the task "
            "given below.",
            "Problems found:\n- " + "\n- ".join(problems),
        )
        problems = lint_reply(message, setup.lint_lang)
        if not problems:
            svc.count("repair_fixed")
    return message, problems


def repair(
    job: Job, setup: Setup, solved: dict[str, Any], message: str, instruction: str, remarks: str
) -> Any:
    """The message rewritten by the repair model as `instruction` says."""
    return job.ask(
        "repair",
        setup.models.get("repair", "sonnet"),
        f"{instruction}\n\n{setup.fmt}",
        f"{remarks}\n\n<task>\n{solved['problem_statement']}"
        f"\n</task>\n\n<message>\n{message}\n</message>{setup.user_lang}",
        REPAIR_SCHEMA,
        (),
        job.svc.timeout("repair"),
    )["message"]


def check(
    job: Job, material: Material, setup: Setup, triaged: Triaged, reply: Reply, text: str
) -> Any:
    """The independent verification of `text` (run again after a step repair, DECISION-011)."""
    solved, figs = reply.solved, reply.figs
    return job.ask(
        "verify",
        setup.models["verify"],
        prompt("verify") + CHECK_IN.get(setup.language, ""),
        f"{material.chat_text}{triaged.note}{material.earlier_text}\n\n"
        f"Mode: {triaged.triage['kind']}\n<solution>\n"
        f"Task as read: {solved['problem_statement']}\n"
        f"Final answer: {solved['final_answer']}\n\n{text}\n</solution>\n\n"
        + (ASSUMED_NOTE if reply.assumed else "")
        + (
            f"The LAST {len(figs)} image(s) are the drawings that will be posted with the reply, "
            f"in order: drawing 1{''.join(f', {n}' for n in list(figs)[1:])}."
            if figs
            else "No drawing accompanies this reply; set figure_ok to true and bad_figures to []."
        ),
        VERIFY_SCHEMA,
        material.paths + [p for p, _ in figs.values()],
        job.svc.timeout("verify"),
    )


def redraw_rejected(
    job: Job, material: Material, setup: Setup, target: Any, reply: Reply, verdict: dict[str, Any]
) -> Reply:
    """One redraw of the rejected drawings with the checker's remarks (2026-11-23, case 214636: the
    boat drawing was thrown away and the reply went out with one picture less)."""
    svc, chat, figs = job.svc, job.chat, reply.figs
    bad = [n for n in verdict.get("bad_figures") or [] if n in figs] or list(figs)
    log.info("%s/%s drawings rejected by the checker: %s", chat, target, bad)
    redrawn = svc.redraw(
        chat,
        target,
        job.ids,
        job.ask,
        setup.models["solve"],
        reply.solved,
        bad,
        verdict.get("issues", ""),
        material.paths,
    )
    # DECISION-021 (owner, 2026-12-07): a drawing rejected twice goes out anyway; drawings make the
    # answer clear
    # DECISION-024 (owner, 2026-12-08): no second full check of the reply; it would send the drawing
    # anyway
    if not redrawn:
        return reply
    log.info("%s/%s drawings redrawn, sent without a second check: %s", chat, target, list(redrawn))
    svc.count("redrawn")
    return replace(reply, figs=dict(sorted({**figs, **redrawn}.items())))


def only_issue(verdict: dict[str, Any], *kinds: str) -> bool:
    """The statement is read right and the checker's complaint is of one of these kinds."""
    return bool(
        verdict["verdict"] == "incorrect"
        and verdict.get("issue_kind") in kinds
        and verdict.get("statement_matches", True)
    )


def verify(
    job: Job, material: Material, setup: Setup, triaged: Triaged, reply: Reply
) -> Reply | None:
    """The independent check, the deterministic checks, and one repair of what they allow."""
    cfg, trace = job.svc.cfg, job.trace
    verdict = check(job, material, setup, triaged, reply, reply.message)
    if reply.figs and not verdict["figure_ok"]:
        reply = redraw_rejected(job, material, setup, triaged.target, reply, verdict)
    cosmetic = cosmetic_difference(verdict, cfg)
    if (
        setup.first_pass
        and not only_issue(verdict, "format", "step")
        and (
            verdict["verdict"] != "correct"
            or (not verdict.get("statement_matches", True) and not cosmetic)
        )
    ):
        # the cheap first pass was not confirmed: opus solves it
        job.returned = job.escalate("unconfirmed")
        return None

    solved, message = reply.solved, reply.message
    chem_problems = chem.check(message)  # arithmetic: atoms, charge and molar masses
    # 2026-11-10: every plain-number equality re-computed, and Chargaff's rule for DNA
    calc_problems = arith.check(message) + bio.check(message)
    trace.update(
        verdict=verdict,
        lint=reply.problems,
        chem=chem_problems,
        calc=calc_problems,
        figures={n: str(p) for n, (p, _) in reply.figs.items()},
    )
    warnings = reply_warnings(solved, chem=chem_problems, calc=calc_problems, cosmetic=cosmetic)
    if cosmetic and not solved.get("reading_changed"):
        trace["cosmetic_statement"] = verdict["issues"]
    trace["warnings"] = warnings
    reply = replace(
        reply,
        verdict=verdict,
        chem=chem_problems,
        calc=calc_problems,
        cosmetic=cosmetic,
        warnings=warnings,
    )
    if only_issue(verdict, "format"):
        return repair_format(job, setup, reply)
    if only_issue(verdict, "step") and cfg.get("step_repair", True):
        return repair_step(job, material, setup, triaged, reply)
    return reply


def repair_format(job: Job, setup: Setup, reply: Reply) -> Reply:
    """The checker's only complaint is the presentation (an incomplete **Shart.**, cases 117 and 164
    of DECISION-004): the reply is reformatted and goes out; a wrong value or reading still
    drafts."""
    verdict = reply.verdict
    message = repair(
        job,
        setup,
        reply.solved,
        reply.message,
        "Reformat a Telegram message as the checker asks. Change layout and the **Shart.** "
        "section only; never change any number, sign, wording of the result, or the maths. "
        "If the statement is missing or incomplete, write it completely from the task given "
        "below.",
        f"Checker's remarks:\n{verdict['issues']}",
    )
    problems = lint_reply(message, setup.lint_lang)
    job.trace["format_repaired"] = verdict["issues"]
    return replace(
        reply, message=message, problems=problems, verdict=dict(verdict, verdict="correct")
    )


def repair_step(
    job: Job, material: Material, setup: Setup, triaged: Triaged, reply: Reply
) -> Reply | None:
    """DECISION-011 (owner, 2026-11-20): the final answer is right and one intermediate value, table
    row or side claim is wrong: the step is corrected and the reply checked again; only a reply the
    second check confirms goes out, otherwise it drafts as before."""
    svc, verdict = job.svc, reply.verdict
    svc.count("step_repair_called")
    message = repair(
        job,
        setup,
        reply.solved,
        reply.message,
        "Correct ONE mistake in a Telegram solution as the checker describes. Change only the "
        "wrong step, table row or remark; keep every other number, sign, step and the final answer "
        "exactly as they are, and keep the layout.",
        f"Checker's remarks:\n{verdict['issues']}",
    )
    again = check(job, material, setup, triaged, reply, message)
    job.trace["step_repair"] = {
        "remarks": verdict["issues"],
        "after": again["verdict"],
        "kind": again.get("issue_kind"),
    }
    if again["verdict"] == "correct" and again.get("statement_matches", True):
        svc.count("step_repaired")
        problems = lint_reply(message, setup.lint_lang)
        return replace(reply, message=message, problems=problems, verdict=again)
    if setup.first_pass:
        # the cheap pass could not be mended: opus solves it
        job.returned = job.escalate("unconfirmed")
        return None
    issues = f"{verdict['issues']} (tuzatish tekshiruvdan o'tmadi: {again['verdict']})"
    return replace(reply, verdict=dict(verdict, issues=issues))
