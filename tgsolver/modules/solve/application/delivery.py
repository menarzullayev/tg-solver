"""The last stage of a job: the checked reply goes to the group, or to the owner as a draft."""

import logging
from typing import Any

from tgsolver.modules.checks.domain.lint import place_figures
from tgsolver.modules.solve.application.intake import Material
from tgsolver.modules.solve.application.job import Job
from tgsolver.modules.solve.application.solving import Reply
from tgsolver.modules.solve.domain.decision import blocking_reason, draft_reason
from tgsolver.modules.telegram.application.ports import UnrenderedPagesError
from tgsolver.modules.telegram.domain.disclosure import with_note, with_warnings
from tgsolver.modules.telegram.presentation.figures import figures_text

log = logging.getLogger("tgsolver")


def decide(job: Job, material: Material, reply: Reply) -> str:
    """Why the reply must stay a draft; "" when it goes to the group."""
    svc = job.svc
    blocked = blocking_reason(
        reply.solved,
        reply.verdict,
        has_figures=bool(reply.figs),
        cosmetic=reply.cosmetic,
        forced=job.forced,
        thread_answers=material.thread_answers,
        max_rechecks=svc.cfg.get("max_rechecks", 3),
        has_earlier=bool(material.earlier),
        min_confidence=svc.rt.min_confidence,
        lang_reason=reply.lang_reason,
        problems=reply.problems,
        to_saved=job.to_saved,
        live=svc.rt.is_live(job.chat),
    )
    return draft_reason(blocked, assumed=reply.assumed, warnings=reply.warnings)


def final_text(reply: Reply, reason: str, ai_note: Any) -> Any:
    """The message with its drawings placed, its warnings (a draft names them in its reason) and
    the AI note."""
    message = place_figures(reply.message, {n: title for n, (_, title) in reply.figs.items()})
    if reply.warnings and not reason:
        message = with_warnings(
            message,
            reply.warnings,
            {
                "chem": reply.chem,
                "calc": reply.calc,
                "reading_note": (reply.solved.get("reading_note") or "").strip(),
            },
        )
    # drafts carry the note too, so a draft sent by hand has it
    return with_note(message) if ai_note else message


def deliver(job: Job, target: Any, reply: Reply, reason: str) -> None:
    svc, chat, ids = job.svc, job.chat, job.ids
    message = final_text(reply, reason, svc.cfg.get("ai_note", True))
    photos = {n: p for n, (p, _) in reply.figs.items()}
    sent = None
    if not reason:
        try:
            sent = svc.send_answer(chat, message, reply_to=target, photos=photos)
        except UnrenderedPagesError as e:
            reason = f"varaqda formula chizilmadi: {e}"
    if reason:
        svc.draft(chat, target, reason, message, batch_ids=ids, photos=photos)
        job.done("draft", reason, message)
        return
    svc.store.record_sent(chat, sent, "reply", chat, target, ids, message, figures_text(photos))
    svc.send_files(chat, photos)
    # a burst of DMs for old tasks risks PEER_FLOOD
    if not job.forced and not job.to_saved and not job.late:
        # DECISION-018, never raises
        svc.dm_copy.queue(chat, target, message, photos, sent, job.sender_id)
    outcome = "replied"
    if reply.assumed:
        outcome = "replied_assumed"
        svc.count("assumed_posted")
        log.info("%s/%s: assumed_posted (%s)", chat, ids, svc.counters_line())
    job.done(outcome, f"confidence={reply.solved['confidence']}", message)
