"""tg-solver: watch Telegram groups and reply to posted tasks with a checked solution.

python -m tgsolver.service                      run the listener
python -m tgsolver.service --once               one poll cycle, then exit
python -m tgsolver.service --replay CHAT ID...  process these messages now; result goes
                                                to Saved Messages, never to the group
"""

import argparse
import collections
import json
import logging
import os
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, cast

from tgsolver.modules.commands.application.owner import CommandsMixin
from tgsolver.modules.commands.application.owner import command_note as command_note
from tgsolver.modules.drawing.domain.plaintext import plain as plain
from tgsolver.modules.drawing.infrastructure import handwrite
from tgsolver.modules.runtime.application.runtime_ops import RuntimeMixin
from tgsolver.modules.runtime.infrastructure import (
    health,
    heartbeat,
    housekeeping,
    lifecycle,
    ops,
)
from tgsolver.modules.runtime.infrastructure.logging_setup import configure_logging
from tgsolver.modules.scheduler.application.jobs import PreDoneError as PreDoneError
from tgsolver.modules.scheduler.application.jobs import SchedulerMixin
from tgsolver.modules.scheduler.infrastructure import backlog
from tgsolver.modules.solve.application.answers import chain_only as chain_only
from tgsolver.modules.solve.application.answers import clean_question as clean_question
from tgsolver.modules.solve.application.answers import cosmetic_difference as cosmetic_difference
from tgsolver.modules.solve.application.answers import unwrap_json_message as unwrap_json_message
from tgsolver.modules.solve.application.answers import with_situation as with_situation
from tgsolver.modules.solve.application.contracts import CHECK_IN as CHECK_IN
from tgsolver.modules.solve.application.contracts import FIRST_LOOK_NOTE as FIRST_LOOK_NOTE
from tgsolver.modules.solve.application.contracts import FIRST_LOOK_SCHEMA as FIRST_LOOK_SCHEMA
from tgsolver.modules.solve.application.contracts import MAX_FIGURES as MAX_FIGURES
from tgsolver.modules.solve.application.contracts import REPAIR_SCHEMA as REPAIR_SCHEMA
from tgsolver.modules.solve.application.contracts import SITUATION_SCHEMA as SITUATION_SCHEMA
from tgsolver.modules.solve.application.contracts import SOLVE_SCHEMA as SOLVE_SCHEMA
from tgsolver.modules.solve.application.contracts import TRIAGE_SCHEMA as TRIAGE_SCHEMA
from tgsolver.modules.solve.application.contracts import VERIFY_SCHEMA as VERIFY_SCHEMA
from tgsolver.modules.solve.application.pipeline import ProcessMixin
from tgsolver.modules.solve.application.prompts import prompt
from tgsolver.modules.solve.infrastructure import langcheck, llm
from tgsolver.modules.storage.domain import retry_policy as policy
from tgsolver.modules.storage.infrastructure import mirror
from tgsolver.modules.storage.infrastructure.mirror import SqlMirror
from tgsolver.modules.storage.infrastructure.retry import SqlRetryQueue
from tgsolver.modules.storage.infrastructure.stats import SqlStats
from tgsolver.modules.storage.infrastructure.store import Store, sender_of
from tgsolver.modules.storage.infrastructure.survival import SqlSurvival
from tgsolver.modules.telegram.application.ports import NoMediaError as NoMediaError
from tgsolver.modules.telegram.domain import group_rules as grouprules
from tgsolver.modules.telegram.domain.group_rules import GroupRules
from tgsolver.modules.telegram.domain.mcp_protocol import McpError
from tgsolver.modules.telegram.domain.messages import is_image as is_image
from tgsolver.modules.telegram.infrastructure import control, dmcopy, dms, reactions, watch
from tgsolver.modules.telegram.infrastructure.mcp_client import McpClient
from tgsolver.modules.telegram.infrastructure.outbox import MAX_RICH_PHOTOS as MAX_RICH_PHOTOS
from tgsolver.modules.telegram.infrastructure.outbox import OutboxMixin
from tgsolver.modules.telegram.infrastructure.outbox import (
    UnrenderedPagesError as UnrenderedPagesError,
)
from tgsolver.modules.telegram.infrastructure.outbox import jpeg_for as jpeg_for
from tgsolver.modules.telegram.presentation.redraw import TelegramMixin

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("tgsolver")


class Service(
    ProcessMixin, TelegramMixin, RuntimeMixin, CommandsMixin, OutboxMixin, SchedulerMixin
):
    def __init__(self, cfg: Any) -> None:
        self.cfg = cfg
        self.data = Path(cfg["data_dir"]).expanduser()
        (self.data / "media").mkdir(parents=True, exist_ok=True)
        self.store = Store(self.data / "state.db")
        self.retry = SqlRetryQueue()
        self.stats_port = SqlStats()
        self.mirror_port = SqlMirror()
        self.survival_port = SqlSurvival()
        self.tg = McpClient(cfg["mcp_server"])
        self.attempts: dict[
            Any, Any
        ] = {}  # only used with config "retry_queue": false (the pre-R1 behaviour)
        # DECISION-006 T6: jobs of different groups run on worker threads. What is shared, and how it is made safe:
        #   store.db      one connection behind a lock (store.LockedDB)
        #   self.tg       McpClient routes every reply to its own caller (mcp_client)
        #   tg_lock       EVERY send, delete and reaction (so none overlap, and send_gap_seconds holds)
        #   render_lock   matplotlib/PIL and handwrite's module lists are not thread-safe: drawing is serialised
        #   llm usage     per thread (llm.usage_here)
        #   self.rt       written only by owner commands; read-only for jobs (plain attribute reads)
        self.workers = max(1, int(cfg.get("workers", 2)))
        self.tg_lock = threading.RLock()
        self.render_lock = threading.RLock()
        self._tl = threading.local()
        self.sched_lock = threading.Lock()
        self.inflight: set[Any] = set()  # chats with a job thread running
        self.pool: Any = None
        self.futures: list[Any] = []
        self.counters: collections.Counter[Any] = collections.Counter()
        self.counter_lock = threading.Lock()
        self.lang = langcheck.Counters()
        policy.CONTENT_MAX_ATTEMPTS = int(cfg.get("max_attempts", policy.CONTENT_MAX_ATTEMPTS))
        self.monitor: Any = None  # health.Monitor, created by main()
        self.reactions = reactions.Reactions(
            self.locked_call,
            enabled=cfg.get("reactions", True),
            off=cfg.get("reactions_off", ()),
            may_react=lambda chat: self.group_rules(chat)["can_react"],
        )
        self.rules = GroupRules(lambda tool, args: self.tg.call(tool, args))
        self.backlog = backlog.Backlog(self)
        self.reacting: dict[
            Any, Any
        ] = {}  # (chat, last id of the batch) -> message carrying our reaction
        # DECISION-017 (2026-11-24): a request is looked at (photos downloaded, triage asked) while its sender is
        # still settling, so the settle wait no longer comes before that work. Key (chat, sender, message ids).
        self.dm_copy = dmcopy.DMCopy(
            self
        )  # DECISION-018: the group answer also goes to the asker's DM (off by default)
        self.pre: dict[Any, Any] = {}  # key -> (time, triage result)
        self.pre_started: dict[
            Any, Any
        ] = {}  # key -> time the look was started (not repeated for the same key)
        self.pre_pool: Any = None
        self.pre_lock = threading.Lock()
        # 2026-11-10: read only the chats that had a new message (wait_for_events); polls when the
        # server has no event tools. config "events": false polls every chat as before
        self.watch = watch.Watcher(
            lambda tool, args, timeout=120: self.tg.call(tool, args, timeout=timeout),
            wait_seconds=cfg.get("poll_seconds", 15),
            full_sweep_seconds=cfg.get("full_sweep_seconds", 300),
        )
        self.deleted: set[Any] = set()
        self.last_send: dict[Any, Any] = {}
        self.fmt = prompt("format") + "\n" + prompt("figure")
        self.rt = control.Runtime(self.data / "runtime.json", cfg)
        self.control_port = control.ControlAdapter()
        self.llm = llm
        self.me = cfg.get("drafts_chat", "me")
        llm.configure(
            cfg, self.data
        )  # "llm": "api" switches every call to the Messages API (DECISION-008)
        handwrite.SIGNATURE = cfg.get(
            "page_signature", handwrite.SIGNATURE
        )  # "" draws no signature
        handwrite.set_layout(cfg.get("page_layout", "a4"))  # a4, a5 or phone
        style = cfg.get("page_style", handwrite.STYLE)  # grid or sepia (DECISION-009)
        handwrite.STYLE = style if style in handwrite.PALETTES else handwrite.STYLE
        handwrite.SPREAD = bool(
            cfg.get("page_spread", handwrite.SPREAD)
        )  # an open notebook: 2 pages, 1 picture
        handwrite.SHOW_DATE = bool(
            cfg.get("page_date", False)
        )  # DECISION-010: no date on the pages
        self.dms = dms.DMWatch(self)
        # accounts that may give commands: the one the service runs as, and the owner's others
        self.owners = {cfg.get("my_user_id"), *cfg.get("owner_ids", [])}
        (self.data / "figures").mkdir(exist_ok=True)

    # ---------- shared-state helpers (T6) ----------
    @property
    def last_fallbacks(self) -> Any:
        return getattr(self._tl, "fallbacks", [])

    @last_fallbacks.setter
    def last_fallbacks(self, value: Any) -> Any:
        self._tl.fallbacks = value

    FORBIDDEN = ("ChannelForbidden", "ChatForbidden")

    def group_rules(self, chat: Any) -> Any:
        """Slow mode and reaction permission of a watched group; no limits for anything else."""
        return (
            self.rules.get(chat)
            if chat in self.rt.chats and not self.is_me(chat)
            else grouprules.NO_LIMITS
        )

    UNSOLVED = {"cannot_solve": "yechib bo'lmadi", "need_clarification": "aniqlashtirish kerak"}

    def replay(self, chat: Any, ids: Any) -> Any:
        my_id = self.cfg["my_user_id"]
        msgs = sorted(self.fetch(chat, 200), key=lambda m: m["id"])
        for m in msgs:
            sid, _ = sender_of(m)
            self.store.add(chat, m, my_id, status="me" if sid == my_id else "done")
        rows = self.store.rows(chat, ids)
        if len(rows) != len(ids):
            sys.exit(f"only {len(rows)} of {len(ids)} messages found in the last 200")
        self.process(rows, to_saved=True)


def single_instance(data: Path) -> Any:
    lock = open(data / "service.lock", "w")
    try:
        import msvcrt

        cast(Any, msvcrt).locking(
            lock.fileno(), cast(Any, msvcrt).LK_NBLCK, 1
        )  # Windows only; mypy on Linux CI has no msvcrt
    except ImportError:
        import fcntl

        cast(Any, fcntl).flock(lock, cast(Any, fcntl).LOCK_EX | cast(Any, fcntl).LOCK_NB)
    except OSError:
        sys.exit("tg-solver is already running")
    return lock


def main() -> Any:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--config", default=str(ROOT / "config.json"))
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--replay", nargs="+", metavar=("CHAT", "ID"))
    ap.add_argument(
        "--usage",
        type=int,
        metavar="DAYS",
        help="print model calls and tokens of the last DAYS days",
    )
    args = ap.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    svc = Service(cfg)
    if args.usage is not None:
        rows = svc.store.usage_report(time.time() - args.usage * 86400)
        for r in rows:
            print(
                f"{r['stage']:12} {r['model']:7} calls={r['calls']:<5} in={r['tokens_in']:<9} out={r['tokens_out']:<8} "
                f"${r['cost']:.3f}"
            )
        print(f"total ${sum(r['cost'] for r in rows):.3f}")
        return None

    # service.log is JSON lines (the template's chain: masking, context); pythonw has no stdout, so the file stays
    handlers: list[logging.Handler] = [
        RotatingFileHandler(
            svc.data / "service.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8"
        )
    ]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    configure_logging("INFO", handlers=handlers)

    if args.replay:
        return svc.replay(args.replay[0], [int(i) for i in args.replay[1:]])
    lock = single_instance(svc.data)  # noqa: F841 - held for the life of the process
    ops.load_secrets_file()  # off unless TGS_SECRETS_FILE is set; fills env before the hooks read it
    svc.monitor = health.Monitor(
        svc.data,
        svc.data / "state.db",
        drafts_chat=svc.me,
        ping_store=svc.store.ping,
        telegram_ok_at=lambda: svc.tg.last_ok,
    )
    ops.start_probes(ops.probe_port_from_env(), svc.monitor.ready)  # off without TGS_PROBE_PORT
    ops.start_sentry()  # off unless SENTRY_DSN is set
    life = lifecycle.Lifecycle(svc.data)
    life.begin()  # reports how the previous run ended
    life.install()
    log.info(
        "started: chats=%s live=%s", list(svc.rt.chats), svc.rt.live
    )  # runtime list, not config's seed
    if not args.once:
        mirror.start(cfg, svc.data, svc.data / "state.db")  # its own thread and connections
        heartbeat.start(
            os.environ.get("HC_PING_KEY", "").strip(),
            lambda: svc.tg.call("get_me", {}, timeout=10),
            svc.monitor.ready,
        )
    pruner = housekeeping.Pruner(svc.data, cfg)
    while True:
        failed = False
        try:
            svc.cycle(wait=args.once)  # the loop does not wait for the job threads; --once does
        except McpError as e:
            log.warning("telegram connection: %s", e)
            svc.tg.close()
            failed = True
        except Exception:
            log.exception("cycle failed")
            failed = True
        try:
            pruner.tick()  # between polls, so no running job loses a file it reads
        except Exception:
            log.exception("housekeeping failed")
        life.heartbeat()
        svc.health_tick()
        if args.once:
            life.end("--once done")
            break
        # in event mode the next cycle's wait_for_events is the pause; after a failure always wait, or a
        # broken connection would turn the loop into a stream of requests
        if failed or not svc.events_on():
            time.sleep(cfg["poll_seconds"])


if __name__ == "__main__":
    main()
