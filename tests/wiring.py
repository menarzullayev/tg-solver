"""Shared fakes for the DECISION-006 integration tests (retry, health, autofix, langcheck, workers, assume-and-state).

Nothing here talks to Telegram or to a model: FakeTg records calls, FakeLLM answers by schema.
"""

import json
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from rawsql import raw

from tgsolver import service
from tgsolver.modules.solve.domain.langcheck_rules import LANG_FIX_SCHEMA
from tgsolver.service import REPAIR_SCHEMA, SOLVE_SCHEMA, TRIAGE_SCHEMA, VERIFY_SCHEMA, Service

ROOT = Path(__file__).resolve().parent.parent
GROUP, ME, HER = "grp", 1808327630, 7
GOOD_UZ = "# Misol\n\n**Shart.** $2+2$ ni toping.\n\n## Javob\n\n$4$"
QUESTION = "Assalomu alaykum! Rasmda topshiriq sharti ko'rinmayapti, iltimos shartini ham yuboring."


class FakeTg:
    """Records every call (thread-safe) and tracks how many send-type calls run at the same moment."""

    SENDS = (
        "send_rich_message",
        "reply_to_message",
        "send_file",
        "send_album",
        "delete_message",
        "send_reaction",
        "remove_reaction",
    )

    def __init__(self, delay=0.0):
        self.calls, self.delay = [], delay
        self.lock = threading.Lock()
        self.active = self.max_active = 0
        self.times = []  # (tool, chat, start, end)
        self.posted = []

    def call(self, tool, args, timeout=120):
        import time

        send = tool in self.SENDS
        with self.lock:
            self.calls.append((tool, args))
            if send:
                self.active += 1
                self.max_active = max(self.max_active, self.active)
        start = time.time()
        try:
            if self.delay and send:
                time.sleep(self.delay)
            if tool == "list_messages":
                return {"results": [{"id": i, "sender": f"Me [id={ME}]"} for i in self.posted]}
            if tool == "reply_to_message":
                with self.lock:
                    self.posted.append(500 + len(self.posted))
                return "Replied to message 11 in chat grp."
            if tool == "get_available_reactions":
                return {"mode": "none"}
            return {"sent": True, "message_id": 900 + len(self.calls), "photos": 0, "blocks": []}
        finally:
            if send:
                with self.lock:
                    self.active -= 1
                    self.times.append((tool, args.get("chat_id"), start, time.time()))

    def close(self):
        pass

    def tools(self, chat=None):
        return [
            t
            for t, a in self.calls
            if t in self.SENDS and (chat is None or a.get("chat_id") == chat)
        ]

    def texts(self, chat):
        return [
            a.get("text", "")
            for t, a in self.calls
            if t == "send_rich_message" and a.get("chat_id") == chat
        ]


class FakeLLM:
    """llm.run stand-in. `solve`, `repair`, `lang_fix`, `verify` are queues or callables; every call is recorded."""

    def __init__(self):
        self.calls = []  # dicts: schema name, model, system, user, kwargs
        self.lock = threading.Lock()
        self.kind = "task"
        self.solve, self.solve_assumed, self.repair, self.lang_fix = [], [], [], []
        self.verify = {
            "verdict": "correct",
            "independent_answer": "4",
            "issues": "",
            "figure_ok": True,
            "bad_figures": [],
            "statement_matches": True,
            "contradicts_earlier": False,
            "issue_kind": "none",
        }
        self.verify_queue = []  # verdict dicts returned first (one per verify call), then self.verify
        self.error = None  # an exception to raise on the next solve
        self.error_always = None  # ... or on every solve

    @staticmethod
    def solved(message=GOOD_UZ, status="solved", **kw):
        return {
            "status": status,
            "problem_statement": "2+2",
            "final_answer": "4",
            "message": message,
            "confidence": 0.95,
            "figures": [],
            "reading_changed": False,
            "disputed": False,
            "drawing_only": False,
            "question": kw.pop("question", ""),
            **kw,
        }

    def names(self):
        return [c["name"] for c in self.calls]

    def __call__(self, model, system, user, schema, images=(), timeout=0, **kw):
        name = {
            id(TRIAGE_SCHEMA): "triage",
            id(SOLVE_SCHEMA): "solve",
            id(REPAIR_SCHEMA): "repair",
            id(VERIFY_SCHEMA): "verify",
            id(LANG_FIX_SCHEMA): "lang_fix",
        }.get(id(schema), "other")
        if name == "solve" and "Assume-and-state mode" in user:
            name = "solve_assumed"
        with self.lock:
            self.calls.append(
                {
                    "name": name,
                    "model": model,
                    "system": system,
                    "user": user,
                    "kw": kw,
                    "timeout": timeout,
                }
            )
        if name == "triage":
            return {"kind": self.kind, "reason": "", "reply_to_id": 11, "summary": "2+2"}
        if name in ("solve", "solve_assumed"):
            if self.error_always is not None and name == "solve":
                raise self.error_always
            if self.error is not None and name == "solve":
                err, self.error = self.error, None
                raise err
            queue = self.solve_assumed if name == "solve_assumed" else self.solve
            item = queue.pop(0) if queue else self.solved()
            if isinstance(item, BaseException):
                raise item
            return item
        if name in ("repair", "lang_fix"):
            queue = self.repair if name == "repair" else self.lang_fix
            item = queue.pop(0) if queue else GOOD_UZ
            if isinstance(item, BaseException):
                raise item
            return {"message": item}
        if name == "verify":
            if self.verify_queue:
                return dict(self.verify_queue.pop(0))
            return dict(self.verify)
        raise AssertionError(f"unexpected schema {schema!r}")


def make_config(data_dir, **over):
    cfg = json.loads(
        (ROOT / "config.json").read_text(encoding="utf-8")
    )  # the COMMITTED one (conftest)
    cfg.update(
        data_dir=str(data_dir),
        mirror=[],
        handwrite=False,
        my_user_id=ME,
        chats=[GROUP],
        drafts_chat="me",
        settle_seconds=0,
        languages={},
        pages_only=[],
        links_ok=[],
        send_gap_seconds={},
        reactions=False,
        max_questions_per_hour=3,
        ask_questions=True,
    )  # DECISION-012: off in production, the mechanism stays tested
    cfg.update(over)
    return cfg


class Base(unittest.TestCase):
    cfg_over = {}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.svc = Service(make_config(self.tmp, **self.cfg_over))
        self.addCleanup(self.svc.store.db.close)
        self.addCleanup(self.shutdown)
        self.tg = self.svc.tg = FakeTg()
        self.svc.rt.is_live = lambda chat: True
        self.llm = FakeLLM()
        patcher = mock.patch.object(service.llm, "run", self.llm)
        patcher.start()
        self.addCleanup(patcher.stop)

    def shutdown(self):
        if self.svc.pool is not None:
            self.svc.pool.shutdown(wait=True)

    def add(
        self, i, chat=GROUP, sender=HER, text="2+2 ni hisoblab bering, iltimos", age_seconds=0, **kw
    ):
        ts = datetime.fromtimestamp(
            datetime.now(timezone.utc).timestamp() - age_seconds, timezone.utc
        )
        self.svc.store.add(
            chat,
            {"id": i, "sender": f"G [id={sender}]", "date": ts.isoformat(), "text": text, **kw},
            ME,
        )

    def process(self, i=11, chat=GROUP, **kw):
        self.add(i, chat)
        self.svc.process(self.svc.store.rows(chat, [i]), **kw)

    def job(self):
        return raw(self.svc.store, "SELECT outcome, detail FROM jobs ORDER BY job DESC").fetchone()

    def outcomes(self):
        return [r[0] for r in raw(self.svc.store, "SELECT outcome FROM jobs ORDER BY job")]
