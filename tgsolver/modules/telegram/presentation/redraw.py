"""Drawing a figure for a reply and redrawing a message; the chat text sent to the model."""

import json
import logging
from datetime import datetime
from typing import Any, cast

from tgsolver.modules.drawing.domain.plaintext import plain
from tgsolver.modules.drawing.infrastructure import figure, handwrite
from tgsolver.modules.runtime.application.state import ServiceState
from tgsolver.modules.solve.application.contracts import (
    MAX_FIGURES,
    SOLVE_SCHEMA,
)

log = logging.getLogger("tgsolver")


class TelegramMixin(ServiceState):
    """Drawing a figure for a reply and redrawing a message; the chat text sent to the model."""

    def draw(self, specs: Any, chat: Any, target: Any, paths: Any, first: Any = 1) -> Any:
        """Render the model's figure specs: {number: (png path, title)} for the ones that drew.
        `first` is the number of the first spec (a redrawn figure keeps its own number)."""
        with self.render_lock:  # matplotlib is not thread-safe
            return self._draw(specs, chat, target, paths, first)

    def _draw(self, specs: Any, chat: Any, target: Any, paths: Any, first: Any = 1) -> Any:
        out = {}
        for n, spec in enumerate([s for s in specs or [] if s.get("needed")][:MAX_FIGURES], first):
            path = self.data / "figures" / f"{chat}_{target}_{n}.png"
            path.with_suffix(".dxf").unlink(
                missing_ok=True
            )  # never send a file left from an earlier run
            try:
                src = spec.get("source_image") or 0
                size = figure.image_size(paths[src - 1]) if 1 <= src <= len(paths) else None
                how = figure.render(spec, path, size)
                if how == "plan":
                    try:  # the AutoCAD file is a bonus, never a blocker
                        cast(Any, figure).plan.write_dxf(spec, path.with_suffix(".dxf"))
                    except Exception as e:
                        log.warning("%s/%s figure %s: no DXF: %s", chat, target, n, e)
                log.info("%s/%s figure %s drawn (%s view)", chat, target, n, how)
                hand = path.with_name(path.stem + "_hand.png")
                hand.unlink(missing_ok=True)
                if (
                    handwrite.hand() and how != "plan"
                ):  # the notebook pages get the pencil version (DECISION-009)
                    try:
                        figure.render_hand(spec, hand, size)
                    except Exception as e:  # the clean picture still goes out
                        log.warning("%s/%s figure %s: no pencil version: %s", chat, target, n, e)
                        hand.unlink(missing_ok=True)
                out[n] = (path, spec.get("title", ""))
            except Exception as e:  # a bad drawing must never block the answer
                log.warning("%s/%s figure %s skipped: %s", chat, target, n, e)
        return out

    def chat_text(
        self,
        context: Any,
        batch: Any,
        images: Any,
    ) -> Any:
        # our question about a task leaves it open: the person's reply must still be taken up
        questions = self.store.question_ids(context[0]["chat"]) if context else set()
        # our answer posted after the batch counts too: a photo answered while "qarab yuboringlar" waited was
        # solved a second time (kimyodan_masalalar_guruh 2645780, IDC_chat 166506, 2026-12-08)
        rows = [*context, *batch]
        answered = (
            self.store.answered_ids(rows[0]["chat"], [r["id"] for r in rows]) if rows else set()
        )
        waiting = {r["reply_to"] for r in context if r["id"] in questions}
        img_no = {mid: n for n, (mid, _) in enumerate(images, 1)}
        lines = []
        for tag, rows in (("context", context), ("NEW", batch)):
            for r in rows:
                who = (
                    "GROUP OWNER (you)"
                    if r["status"] == "me"
                    else "GROUP OWNER (second account)"
                    if r["sender_id"] in self.owners
                    else r["sender"]
                )
                when = datetime.fromtimestamp(r["ts"]).strftime("%H:%M")
                extra = ""
                if r["media"]:
                    extra = (
                        f" [image {img_no[r['id']]}]"
                        if r["id"] in img_no
                        else f" [{r['media']}, not shown]"
                    )
                if r["id"] in answered:
                    extra += " [ANSWERED by group owner]"
                elif r["id"] in waiting:
                    extra += " [not solved yet: the group owner asked for the missing part and is still waiting]"
                reply = f" (reply to {r['reply_to']})" if r["reply_to"] else ""
                lines.append(f"{tag} id={r['id']} {when} {who}{reply}: {plain(r['text'])}{extra}")
        return "<chat>\n" + "\n".join(lines) + "\n</chat>"

    def redraw(
        self,
        chat: Any,
        target: Any,
        ids: Any,
        ask: Any,
        model: Any,
        solved: Any,
        bad: Any,
        remarks: Any,
        paths: Any,
    ) -> Any:
        """Ask for corrected specs of the drawings the checker rejected and render them: {number: (path, title)}.
        Never raises: without a redraw the first drawing goes out (DECISION-021)."""
        try:
            needed = [f for f in solved.get("figures") or [] if f.get("needed")][:MAX_FIGURES]
            schema = {
                "type": "object",
                "required": ["figures"],
                "properties": {"figures": cast(Any, SOLVE_SCHEMA)["properties"]["figures"]},
            }
            if not any(1 <= n <= len(needed) for n in bad):
                return {}
            got = ask(
                "redraw",
                model,
                "You correct figure specifications for a school-problem solution. Return `figures` with EXACTLY "
                "as many entries as the list you are given, in the same order. Entries whose number is not in "
                "the rejected list: copy them unchanged. For each rejected entry fix the specification so the "
                "drawing shows what the checker says is missing (every given quantity labelled, vectors as "
                "arrows, nothing crowded). Keep all names and numbers of the task as they are.",
                f"<task>\n{solved['problem_statement']}\n</task>\n\nRejected drawings (1-based): {bad}\n"
                f"Checker's remarks:\n{remarks}\n\n<figures>\n"
                f"{json.dumps(needed, ensure_ascii=False)}\n</figures>",
                schema,
                paths,
                self.timeout("solve"),
            )
            new = got.get("figures") or []
            out = {}
            for n in bad:
                if 1 <= n <= len(needed) and n <= len(new) and new[n - 1].get("needed"):
                    out.update(self.draw([new[n - 1]], chat, target, paths, first=n))
            log.info("%s/%s redraw of %s: %s", chat, target, bad, sorted(out))
            return out
        except Exception as e:
            log.warning("%s/%s redraw failed: %s", chat, target, e)
            return {}
