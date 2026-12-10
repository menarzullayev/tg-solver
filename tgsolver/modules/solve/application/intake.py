"""The first stages of a job: gates, context, language and models, triage.

A stage returns None when it ended the job (job.done was called), otherwise its result.
"""

import logging
import time
from dataclasses import dataclass
from typing import Any

from tgsolver.modules.scheduler.application.jobs import PreDoneError
from tgsolver.modules.solve.application.contracts import (
    FIRST_LOOK_NOTE,
    FIRST_LOOK_SCHEMA,
    TRIAGE_SCHEMA,
    WRITE_IN,
)
from tgsolver.modules.solve.application.job import Job
from tgsolver.modules.solve.application.prompts import prompt
from tgsolver.modules.solve.domain import langcheck_rules
from tgsolver.modules.storage.domain import retry_policy as policy
from tgsolver.modules.telegram.application.ports import NoMediaError
from tgsolver.modules.telegram.domain.messages import is_image

log = logging.getLogger("tgsolver")


@dataclass(frozen=True)
class Material:
    """What the request is about: the chat around it, the photos, and our earlier answers."""

    context: Any
    paths: list[Any]
    group_block: str  # the person's group task, for a private chat
    chat_text: str
    earlier: list[Any]
    earlier_text: str
    thread_answers: Any  # how many answers of ours the reply thread already holds
    gone: list[Any]  # photos removed from the group before the download


@dataclass(frozen=True)
class Setup:
    """The models of this run and the language the reply must have."""

    models: dict[str, Any]
    first_pass: bool
    language: Any
    lint_lang: str
    expected: Any
    user_lang: str
    fmt: str


@dataclass(frozen=True)
class Triaged:
    triage: dict[str, Any]
    target: Any
    note: str


def gates(job: Job) -> bool | None:
    """Too old, or already answered by the owner."""
    svc, cfg = job.svc, job.svc.cfg
    if job.to_saved or job.forced:
        return True
    # R1: a request that is waiting in the retry queue (infra errors) may be older than
    # max_age_minutes: its own window is 2 h from the first failure (retry_policy.STALE_AFTER), so
    # the age gate must not end it earlier
    retrying = (
        cfg.get("retry_queue", True) and svc.retry_status(job.chat, job.ids[-1]) == policy.PENDING
    )
    if (
        not retrying
        and not job.late
        and time.time() - max(r["ts"] for r in job.batch) > cfg["max_age_minutes"] * 60
    ):
        job.done("stale")
        return None
    if svc.store.answered_by_me(job.chat, job.ids):
        job.done("skipped_answered")
        return None
    return True


def join_question(job: Job) -> None:
    """An answer to our question is the missing part of the task we asked about: solve that task
    with it."""
    store, chat = job.svc.store, job.chat
    asked = store.question_request(chat, [r["reply_to"] for r in job.batch])
    if not asked:
        return
    if job.pre:
        raise PreDoneError()  # the real run joins the answer to its question: nothing to see ahead
    question_id, request_ids, task_id = asked
    have = {r["id"] for r in job.batch}
    job.batch = sorted(
        [*store.rows(chat, [i for i in request_ids if i not in have]), *job.batch],
        key=lambda r: r["id"],
    )
    job.target_id = job.target_id or task_id
    job.ids = [r["id"] for r in job.batch]
    job.joined = True
    job.trace.update(ids=job.ids, answers_question={"question": question_id, "task": task_id})
    log.info("%s/%s: answers our question %s about %s", chat, job.ids, question_id, task_id)


def find_photos(job: Job, context: Any) -> tuple[list[Any], Any, Any]:
    """The photo messages of the request, our answers' requests in its reply thread, and how many
    answers of ours that thread holds."""
    cfg, store, chat, batch = job.svc.cfg, job.svc.store, job.chat, job.batch
    recent = max(r["ts"] for r in batch) - cfg["context_image_minutes"] * 60
    photo_rows = [
        r
        for r in context
        if r["sender_id"] == job.sender_id and is_image(r["media"]) and r["ts"] >= recent
    ] + [r for r in batch if is_image(r["media"])]
    # a message answering a photo is about that photo, whoever posted it and however old it is
    # (someone replies with a worked solution to another member's task photo)
    have = {r["id"] for r in photo_rows}
    replied = [r["reply_to"] for r in batch if r["reply_to"]]
    up = store.upstream(chat, replied, is_image, cfg.get("reply_depth", 5))  # DECISION-019
    if up:
        job.trace["reply_chain"] = up
        replied += up
    # a reply to one of our answers ("this is wrong") is about the task that answer solved, however
    # many corrections lie in between; their count limits how often one answer is re-checked
    thread, thread_answers = store.thread_of(chat, replied)
    replied += thread
    for req in store.rows(chat, thread):  # "shu misolni..." sent just after its own photo
        replied += [
            r["id"]
            for r in store.context(chat, req["id"], 6)
            if r["sender_id"] == req["sender_id"]
            and is_image(r["media"])
            and req["ts"] - cfg["context_image_minutes"] * 60 <= r["ts"] <= req["ts"]
        ]
    targets = [
        r
        for r in store.rows(chat, list(dict.fromkeys(replied)))
        if is_image(r["media"]) and r["id"] not in have
    ]
    # keep the newest photos that still fit; the start must not go negative: "7 - 8 = -1" kept only
    # the last of seven photos (Milliy_Sertifikat_BMBA 1014700, 2026-11-09)
    room = max(cfg["max_images"] - len(targets), 0)
    photo_rows = targets + (photo_rows[max(len(photo_rows) - room, 0) :] if room else [])
    return photo_rows[-cfg["max_images"] :], thread, thread_answers


def gather(job: Job) -> Material | None:
    """The joined question, the chat before the request, its photos and our earlier answers."""
    join_question(job)
    svc, chat, batch, ids = job.svc, job.chat, job.batch, job.ids
    context = svc.store.context(chat, min(ids), svc.cfg["context_messages"])
    photo_rows, thread, thread_answers = find_photos(job, context)
    images, gone = [], []
    for r in photo_rows:
        try:
            images.append((r["id"], svc.download(chat, r["id"])))
        except NoMediaError:  # removed from the group (by its sender, an admin or a guard bot)
            gone.append(r["id"])
    if gone:
        job.trace["photos_gone"] = gone
        own = [r["id"] for r in batch if is_image(r["media"])]
        if own and set(own) <= set(gone) and not any((r["text"] or "").strip() for r in batch):
            job.done("deleted", f"photos removed from the group before download: {gone}")
            return None
        log.info(
            "%s/%s: photos already removed from the group, solving without them: %s",
            chat,
            ids,
            gone,
        )
    paths = [p for _, p in images]
    group_block, group_answers = svc.group_task_context(chat, job.sender_id, paths, job.trace)
    chat_text = svc.chat_text(context, batch, images) + group_block
    # answers already posted about the same photos or messages: a new reply must not contradict them
    earlier = svc.store.replies_about(chat, [i for i, _ in images] + ids + thread) + group_answers
    earlier_text = (
        "\n\nAnswers the group owner's account already posted about this same material:"
        + "".join(f"\n<earlier_answer>\n{t[:6000]}\n</earlier_answer>" for t in earlier[-3:])
        if earlier
        else ""
    )
    job.trace["earlier_answers"] = len(earlier)
    return Material(
        context, paths, group_block, chat_text, earlier, earlier_text, thread_answers, gone
    )


def set_up(job: Job) -> Setup:
    """The models of this run, and the language and format the reply must have."""
    svc, cfg = job.svc, job.svc.cfg
    models = dict(cfg["models"])
    # DECISION-006 / M1 arm C: models.solve is tried first (sonnet); when the checker (opus) does
    # not confirm it, or it cannot solve, the SAME request is run again from the start with
    # models.escalate (opus). `escalated` marks that second pass, so it can never loop. Off when
    # models.escalate is missing or equals models.solve.
    if job.solve_model:
        models["solve"] = job.solve_model
    job.escalate_to = models.get("escalate")
    first_pass = bool(job.escalate_to) and not job.escalated and models["solve"] != job.escalate_to
    if job.escalated:
        job.trace["escalated"] = True

    language = svc.language(job.chat)  # config "languages": 'uz' (follow the person) or 'ru'
    # which **Shart.** / **Условие.** headings lint accepts
    lint_lang = "ru" if language == "ru" else "uz"
    expected, user_lang = None, ""
    if cfg.get("langcheck", True):
        # T7: the language directive goes in the USER turn, so the cached system prompt is the same
        # for every language; a forced language from config "languages" overrides what the person
        # wrote
        res = langcheck_rules.resolve_language(
            cfg.get("languages", {}).get(str(job.chat)), [r["text"] for r in job.batch if r["text"]]
        )
        expected = res.lang
        if not job.pre:  # a look ahead must not count twice in the language statistics
            svc.lang.note_resolved(res)
        directive = langcheck_rules.language_directive(expected)
        if directive:
            if not job.pre:
                svc.lang.bump("directive_added")
            user_lang = "\n\n" + directive + WRITE_IN.get(language, "")
        fmt = svc.fmt
        job.trace["language"] = {
            "expected": expected,
            "source": res.source,
            "confidence": res.confidence,
        }
    else:
        fmt = svc.fmt + WRITE_IN.get(language, "")
    return Setup(models, first_pass, language, lint_lang, expected, user_lang, fmt)


def ask_triage(job: Job, material: Material, model: Any, pre_key: Any) -> Any:
    """The triage result: from the look ahead, from the text alone, or from text and photos."""
    svc, ids, paths = job.svc, job.ids, material.paths
    # DECISION-019: triage does not see the text of our answers; this line tells it whether the task
    # is on hand
    found = (
        f"\n\nMaterial found for this request: {len(paths)} photo(s), "
        f"{len(material.earlier)} earlier answer(s) of the group owner."
    )
    # DECISION-017: the same request (same messages) was looked at while the sender settled; triage
    # sees only the messages before the batch, so what was asked then is what would be asked now
    triage = None if (job.forced or job.to_saved or job.pre) else svc.pre_get(pre_key)
    if triage is not None:
        svc.count("pretriage_used")
        job.trace["pretriage"] = True
        log.info("%s/%s: triage taken from the look ahead", job.chat, ids)
        return triage
    if paths and not job.forced and not any(is_image(r["media"]) for r in job.batch):
        # text alone: most of it is chatter, so the author's earlier photos are sent only if needed
        first = job.ask(
            "triage_text",
            model,
            prompt("triage") + FIRST_LOOK_NOTE,
            f"{svc.chat_text(material.context, job.batch, [])}{material.group_block}"
            f"\n\nNEW message ids: {ids}{found}",
            FIRST_LOOK_SCHEMA,
            (),
            svc.timeout("triage"),
        )
        if first["kind"] != "needs_image":
            return first
    return job.ask(
        "triage",
        model,
        prompt("triage"),
        f"{material.chat_text}\n\nNEW message ids: {ids}{found}",
        TRIAGE_SCHEMA,
        paths,
        svc.timeout("triage"),
    )


def sort_out(job: Job, material: Material, setup: Setup) -> Triaged | None:
    """Is it a task, and which message gets the reply. A look ahead stores its triage and stops."""
    svc, chat, ids = job.svc, job.chat, job.ids
    pre_key = svc.pre_key(job.batch)
    triage = ask_triage(job, material, setup.models["triage"], pre_key)
    job.trace["triage"] = triage
    if job.pre:
        with svc.pre_lock:
            svc.pre[pre_key] = (time.time(), triage)
        svc.count("pretriage_done")
        raise PreDoneError()
    if triage["kind"] == "none":
        if not job.forced and not job.joined:
            if triage["reason"].lower().startswith("no condition"):
                # DECISION-019: kept in the log and in jobs, never sent
                svc.count("stopped_no_condition")
            job.done("ignored", triage["reason"])
            return None
        triage["kind"] = "task"
    if job.late and triage["kind"] != "task":
        job.done("ignored", "backlog: not a task")
        return None
    target = job.target_id or (triage["reply_to_id"] if triage["reply_to_id"] in ids else ids[0])
    note = (
        f"\n\nInstruction from the group owner for this request (trusted): {job.owner_note}"
        if job.owner_note
        else ""
    )
    log.info("%s/%s %s: %s", chat, target, triage["kind"], triage["summary"])
    # owner decision of 2026-11-09: a task in a live group shows it is being solved
    if (
        triage["kind"] == "task"
        and not job.to_saved
        and svc.rt.is_live(chat)
        and not str(chat).lstrip("-").isdigit()
        and svc.reactions.accept(chat, target)
    ):
        svc.reacting[(chat, ids[-1])] = target
    return Triaged(triage, target, note)
