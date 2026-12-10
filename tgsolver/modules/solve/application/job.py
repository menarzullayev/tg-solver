"""One process() call: its input, what the stages change in it, and how it ends."""

import json
import logging
from dataclasses import dataclass, field
from typing import Any

from tgsolver.modules.runtime.application.state import ServiceState
from tgsolver.modules.scheduler.application.jobs import PreDoneError

log = logging.getLogger("tgsolver")


@dataclass(eq=False, repr=False)
class Job:
    """Made for one process() call and passed to its stages, never stored on the service (jobs of
    different chats run at the same time). done(), ask() and escalate() read the fields when they
    run: an answer to our question changes `batch`, `ids` and `target_id` on the way."""

    svc: ServiceState
    batch: Any
    to_saved: Any = False
    forced: Any = False
    owner_note: Any = ""
    target_id: Any = None
    solve_model: Any = None
    escalated: Any = False
    pre: Any = False
    late: Any = False
    chat: Any = field(init=False)
    sender_id: Any = field(init=False)  # of the message that started the job, also after the join
    ids: list[Any] = field(init=False)
    trace: dict[str, Any] = field(init=False)  # the jobs JSON, in the order the keys are set
    joined: bool = field(init=False, default=False)  # the batch answers a question of ours
    escalate_to: Any = field(init=False, default=None)
    # what confirm() or the escalated run returned, when a stage ended the job with it
    returned: Any = field(init=False, default=None)

    def __post_init__(self) -> None:
        self.chat, self.sender_id = self.batch[0]["chat"], self.batch[0]["sender_id"]
        self.ids = [r["id"] for r in self.batch]
        self.trace = {"chat": self.chat, "ids": self.ids}

    def done(self, outcome: Any, detail: Any = "", answer: Any = "") -> None:
        if self.pre:  # a look ahead never ends a job: the real run decides on its own
            raise PreDoneError()
        svc, chat, ids = self.svc, self.chat, self.ids
        log.info("%s/%s -> %s %s", chat, ids, outcome, detail[:200])
        self.trace.update(outcome=outcome, detail=detail, message=answer)
        (svc.data / "jobs").mkdir(exist_ok=True)
        (svc.data / "jobs" / f"{chat}_{ids[-1]}.json").write_text(
            json.dumps(self.trace, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        if not self.to_saved:
            svc.store.finish(chat, self.sender_id, ids, outcome, detail, answer)
        held = svc.reacting.pop((chat, ids[-1]), None)
        if held is not None:  # "done" on a posted answer, taken off on any other ending
            svc.reactions.finish(chat, held, outcome in ("replied", "replied_assumed", "confirmed"))

    def ask(self, stage: Any, *args: Any) -> Any:
        return self.svc.ask(self.chat, self.ids[-1], stage, *args)

    def escalate(self, why: Any) -> Any:
        """The same request again from the start, gates included, with the stronger model."""
        self.svc.count("escalated_" + why)
        log.info("%s/%s: escalating to %s (%s)", self.chat, self.ids, self.escalate_to, why)
        return self.svc.process(
            self.batch,
            self.to_saved,
            self.forced,
            self.owner_note,
            self.target_id,
            solve_model=self.escalate_to,
            escalated=True,
            late=self.late,
        )
