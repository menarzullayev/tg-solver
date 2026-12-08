"""tg-solver: watch Telegram groups and reply to posted tasks with a checked solution.

python -m tgsolver.service                      run the listener
python -m tgsolver.service --once               one poll cycle, then exit
python -m tgsolver.service --replay CHAT ID...  process these messages now; result goes
                                                to Saved Messages, never to the group
"""

import argparse
import collections
import contextlib
import json
import logging
import re
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, cast

from . import (
    autofix,
    backlog,
    control,
    dmcopy,
    dms,
    figure,
    grouprules,
    handwrite,
    health,
    housekeeping,
    langcheck,
    lifecycle,
    llm,
    mirror,
    reactions,
    recent,
    rejected,
    retry,
    stats,
    survival,
    watch,
)
from .disclosure import NOTES, REACTION_ASK, language_of, with_note, with_warnings
from .grouprules import GroupRules
from .mcp_client import McpClient, McpError
from .modules.checks.domain import arith, bio, chem
from .modules.checks.domain.lint import (
    FIGURE_MARK_RE,
    lint_reply,
    place_figure,
    place_figures,
    split_message,
)
from .plaintext import plain
from .store import Store, parse_sender, sender_of

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("tgsolver")

TRIAGE_SCHEMA = {
    "type": "object",
    "required": ["kind", "reason", "reply_to_id", "summary"],
    "properties": {
        "kind": {"type": "string", "enum": ["task", "check", "none"]},
        "reason": {"type": "string"},
        "reply_to_id": {"type": "integer"},
        "summary": {"type": "string"},
    },
}
# a text message's first look, without the photos its author posted earlier
FIRST_LOOK_SCHEMA = {
    **TRIAGE_SCHEMA,
    "properties": {
        **cast(Any, TRIAGE_SCHEMA["properties"]),
        "kind": {"type": "string", "enum": ["task", "check", "none", "needs_image"]},
    },
}
FIRST_LOOK_NOTE = """

This is a first look: photos the same person posted earlier are not shown; they appear as
"[photo, not shown]". Choose "needs_image" when the NEW messages may refer to such a photo (for
example "shuni ishlab bering", "2-misol", "bu to'g'rimi", a correction or an added detail) or when
you cannot decide without seeing it. Otherwise classify as above."""
SOLVE_SCHEMA = {
    "type": "object",
    "required": [
        "status",
        "problem_statement",
        "final_answer",
        "message",
        "confidence",
        "figures",
        "reading_changed",
        "disputed",
        "drawing_only",
    ],
    "properties": {
        "reading_changed": {"type": "boolean"},
        "disputed": {"type": "boolean"},
        "drawing_only": {"type": "boolean"},
        "figures": {"type": "array", "items": figure.FIGURE_SCHEMA},
        "status": {
            "type": "string",
            "enum": ["solved", "solution_is_correct", "need_clarification", "cannot_solve"],
        },
        "problem_statement": {"type": "string"},
        "final_answer": {"type": "string"},
        "message": {"type": "string"},
        "confidence": {"type": "number"},
        "question": {"type": "string"},
        "reading_note": {"type": "string"},
    },
}
VERIFY_SCHEMA = {
    "type": "object",
    "required": [
        "verdict",
        "independent_answer",
        "issues",
        "figure_ok",
        "bad_figures",
        "statement_matches",
        "contradicts_earlier",
        "issue_kind",
        "statement_difference_matters",
    ],
    "properties": {
        "issue_kind": {"type": "string", "enum": ["none", "format", "step", "answer"]},
        "statement_difference_matters": {"type": "boolean"},
        "statement_matches": {"type": "boolean"},
        "contradicts_earlier": {"type": "boolean"},
        "figure_ok": {"type": "boolean"},
        "bad_figures": {"type": "array", "items": {"type": "integer"}},
        "verdict": {"type": "string", "enum": ["correct", "incorrect", "unsure"]},
        "independent_answer": {"type": "string"},
        "issues": {"type": "string"},
    },
}
MAX_FIGURES = 6
SLOW_MODE_MARGIN = 5  # seconds added to a group's own slow mode (DECISION-021)
# DECISION-006 T1 run-away guards, by stage: (--effort, --max-budget-usd). Overridable with config.json
# "effort" / "budget_usd" (same keys), switched off as a whole with "llm_guards": false.
DEFAULT_EFFORT = {"solve": "medium", "solve_assumed": "medium", "verify": "medium"}
DEFAULT_BUDGET = {
    "triage": 0.05,
    "triage_text": 0.05,
    "solve": 1.0,
    "solve_assumed": 1.0,
    "verify": 0.6,
    "repair": 0.3,
    "lang_fix": 0.3,
}
TIMEOUT_CAP = {
    "solve": 300,
    "verify": 180,
}  # seconds; min(config value, cap); config "timeout_caps" overrides
TIMEOUT_BASE = {
    "redraw": "solve",
    "repair": "solve",
    "solve_assumed": "solve",
    "lang_fix": "verify",
}
ASSUMED_NOTE = (
    "Note: this reply was written in assume-and-state mode: the task had one ambiguous value or word, and the solver "
    "chose the most plausible reading and stated it in the **Shart.** section (and in a one-sentence reading note). "
    "Check the solution under that stated reading, and set statement_matches to false only if the stated "
    "reading is not a plausible reading of the task as written.\n\n"
)
TAXMIN = "**Taxmin."  # the visible first line of an assume-and-state answer
ASSUME_DIRECTIVE = """

Assume-and-state mode (owner decisions of 2026-11-23, DECISION-013): do NOT ask the person anything.
Solve ONLY problems whose condition AND question are fully visible. Never guess what a cut-off or missing question asks,
never invent a "sample" problem for a request without a concrete problem; if no problem is fully visible, return
"need_clarification" (nothing is posted to the group then).
If ONE value or word of a visible problem is ambiguous (handwriting, a figure that could be 7 or 1, a phrase with two
meanings), choose the most plausible reading, solve completely under it, write the chosen reading in the **Shart.**
section, put ONE specific sentence in `reading_note` in the reply language (for example "Rasmda 7 yoki 1 ko'rinadi:
7 olindi."), and set `reading_changed` true. `status` must be "solved". There is no `**Taxmin.**` line."""
MAX_RICH_PHOTOS = 10  # pictures one rich message can hold (server limit)
QUESTION_BAD = re.compile(
    r"[$\\`*]|https?://|t\.me/|@\w", re.I
)  # goes out as plain text, with nothing a guard bot dislikes
BOT_SENDER = re.compile(r"\(@\w*bot\)", re.I)  # Telegram requires a bot's username to end in "bot"
# Only words that cannot carry a request: a wider keyword filter was measured on 97 real requests
# and lost 6 of them ("Срочна ёрдам кк"), so anything unknown still goes to triage.
SMALL_TALK = frozenset(
    """rahmat raxmat kattakon katta tashakkur spasibo ha xa yoq yo'q yoʻq ok okay oke mayli xop xo'p
assalomu assalom alaykum aleykum salom hammaga barchaga va valaykum vaalaykum tushundim tushunarli buldi boldi bo'ldi
boʻldi aka opa ustoz sizi sizga ham juda ko'p kop koʻp
рахмат катта катакон ха йук ок майли хоп ассалому алайкум салом ака опа устоз жуда куп
спасибо большое да нет привет здравствуйте хорошо понял поняла понятно""".split()
)
WORD = re.compile(r"[^\W\d_]+(?:['ʻ’`][^\W\d_]+)?")


class UnrenderedPages(Exception):
    """A pages-only answer whose handwritten pages would show raw LaTeX."""


class PreDone(Exception):
    """Ends a pre-triage run (process(pre=True)): it stops after the triage call, or at any early ending, and
    writes nothing a real job writes (no job file, no store.finish, no reaction, no counters)."""


def chain_only(spec: Any) -> Any:
    """True for a drawing that is a chain of steps (a scheme spec fills `scheme` and nothing else)."""
    return (spec.get("scheme") or {}).get("kind") == "chain"


SITUATION_SYSTEM = """Every drawing of this solution is a chain of computing steps; none shows the situation (owner,
2026-12-08, DECISION-025). For each problem of the solution give ONE drawing of the situation itself, by the rules
below: chemistry a scheme of kind "vessels" (each flask with what is in it and its amount, what is added on the arrow
into it, a gas that leaves as `gas`, the asked quantity with role "result"); physics the bodies, their positions,
forces and motion; geometry the figure; algebra or arithmetic a graph, a number line, a "tree" or a "sets" scheme of
the notions. Never a scheme of kind "chain". `before` is the number (1-based) of the existing drawing of that problem
that the new one goes before. Use only the names and numbers of the solution. `needed` is true."""
SITUATION_SCHEMA = {
    "type": "object",
    "required": ["figures"],
    "properties": {
        "figures": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["before", "figure"],
                "properties": {"before": {"type": "integer"}, "figure": figure.FIGURE_SCHEMA},
            },
        }
    },
}


def with_situation(specs: Any, new: Any, message: Any) -> Any:
    """Put the situation drawings `new` ({before: [spec, ...]}) in front of the drawings they belong to: (specs, message)
    with every {{figure N}} mark renumbered and the new marks on the lines before it."""
    order, place = [], {}
    for i, s in enumerate(specs, 1):
        marks = []
        for sp in new.get(i, []):
            order.append(sp)
            marks.append(len(order))
        order.append(s)
        place[i] = [*marks, len(order)]

    def mark(m: Any) -> Any:
        i = int(m.group(1) or 1)
        return "\n\n".join("{{figure %d}}" % k for k in place[i]) if i in place else m.group(0)

    return order, FIGURE_MARK_RE.sub(mark, message)


def is_small_talk(text: Any, media: Any = None) -> Any:
    """A greeting or thanks with nothing to solve; digits, a question mark or any media keep it for triage."""
    text = text or ""
    if media or "?" in text or re.search(r"\d", text):
        return False
    return all(w in SMALL_TALK for w in WORD.findall(text.lower().replace("[empty]", "")))


COMMAND = ".solve"  # the owner replies with this to an old message to have it solved
COMMAND_NEIGHBOUR_SECONDS = 180
MAX_NOTE_CHARS = 500


def command_note(text: Any) -> Any:
    """The owner's extra instruction after `.solve`, or None when the text is not the command."""
    text = (text or "").strip()
    head, _, rest = text.partition(" ")
    if head.lower() != COMMAND and not text.lower().startswith(COMMAND + "\n"):
        return None
    return (rest if head.lower() == COMMAND else text[len(COMMAND) :]).strip()[:MAX_NOTE_CHARS]


def message_ts(m: Any) -> Any:
    return datetime.fromisoformat(m["date"]).timestamp()


IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")


def is_image(media: Any) -> Any:
    """A photo, or a picture sent as a file (document: name.png)."""
    media = (media or "").strip().lower()
    return media == "photo" or (media.startswith("document:") and media.endswith(IMAGE_EXTS))


class NoMedia(McpError):
    """The message has no downloadable media."""


REPAIR_SCHEMA = {
    "type": "object",
    "required": ["message"],
    "properties": {"message": {"type": "string"}},
}


# Groups write in Uzbek unless config.json "languages" names another language for them.
WRITE_IN = {
    "ru": """

## Language of this group (overrides everything above about language)

Write the whole message in Russian with the usual Russian mathematical terms, also when the person
wrote in another language. Wherever these instructions name Uzbek wording, use Russian: `**Условие.**`
instead of `**Shart.**`, `## Ответ` instead of `## Javob`, "Пример задачи:" instead of "Namuna misol:".
Collapsible summaries are in Russian too. The example above shows the layout only."""
}
CHECK_IN = {
    "ru": """

This group is answered in Russian by design: the reply's **Условие.** section is the **Shart.** section
named above, and "Пример задачи" is "Namuna misol". Do not count the language as a mistake."""
}


def clean_question(text: Any) -> Any:
    """The question the model wants to ask the person, or None when it may not go to a group as it is."""
    text = (text or "").strip()
    return text if 10 <= len(text) <= 300 and not QUESTION_BAD.search(text) else None


def unwrap_json_message(solved: Any) -> Any:
    """(solved, changed). A model may put its whole structured answer, `{"message": "...", "figures": []}`, into the
    `message` field (2026-11-17, Sonnet, oliy_matematika_tv 2746448: the draft was raw JSON, the format check and the
    repair both failed on it). Only a JSON object with a non-empty string `message` is opened; any other text,
    including a real answer that happens to start with "{", is left as it is."""
    text = solved.get("message")
    if not isinstance(text, str):
        return solved, False
    stripped = text.strip()
    if not (stripped.startswith("{") and stripped.endswith("}")):
        return solved, False
    try:
        obj = json.loads(stripped)
    except ValueError:
        return solved, False
    inner = obj.get("message") if isinstance(obj, dict) else None
    if not isinstance(inner, str) or not inner.strip():
        return solved, False
    out = dict(solved, message=inner)
    if not solved.get("figures") and isinstance(obj.get("figures"), list):
        out["figures"] = obj["figures"]
    return out, True


def cosmetic_difference(verdict: Any, cfg: Any) -> Any:
    """DECISION-011: the checker says the statement differs from the photo but the difference changes no result, and the
    solution is otherwise correct."""
    return bool(
        not verdict.get("statement_matches", True)
        and verdict.get("verdict") == "correct"
        and verdict.get("statement_difference_matters") is False
        and cfg.get("cosmetic_statement_ok", True)
    )


def prompt(name: Any) -> Any:
    return (ROOT / "prompts" / f"{name}.md").read_text(encoding="utf-8")


def jpeg_for(path: Any) -> Any:
    """A PNG page as a JPEG next to it, for Telegram. Since 2026-11-21 ~21:13 the server answers IMAGE_PROCESS_FAILED
    to these PNG pages (rich messages, albums and single photos alike) while the same picture as a JPEG goes
    through; any other path, a missing file or a failed conversion is returned unchanged."""
    p = Path(str(path))
    if p.suffix.lower() != ".png" or not p.is_file():
        return str(path)
    out = p.with_suffix(".jpg")
    try:
        if not out.is_file() or out.stat().st_mtime < p.stat().st_mtime:
            from PIL import Image

            with Image.open(p) as im:
                if im.mode in ("RGBA", "LA", "P"):
                    im = cast(Any, im).convert("RGBA")
                    flat = Image.new("RGB", im.size, (255, 255, 255))
                    flat.paste(im, mask=im.getchannel("A"))
                    im = cast(Any, flat)
                im.convert("RGB").save(out, "JPEG", quality=92, subsampling=0)
        return str(out)
    except Exception as e:  # the PNG still goes out as before
        log.warning("jpeg_for %s: %s", p.name, e)
        return str(path)


class Service:
    def __init__(self, cfg: Any) -> None:
        self.cfg = cfg
        self.data = Path(cfg["data_dir"]).expanduser()
        (self.data / "media").mkdir(parents=True, exist_ok=True)
        self.store = Store(self.data / "state.db")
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
        retry.CONTENT_MAX_ATTEMPTS = int(cfg.get("max_attempts", retry.CONTENT_MAX_ATTEMPTS))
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

    def locked_call(self, tool: Any, args: Any, **kw: Any) -> Any:
        """A Telegram call that must not overlap another send, delete or reaction."""
        with self.tg_lock:
            return self.tg.call(tool, args, **kw)

    def count(self, name: Any, by: Any = 1) -> Any:
        with self.counter_lock:
            self.counters[name] += by

    def counters_line(self) -> Any:
        with self.counter_lock:
            return "counters " + " ".join(f"{k}={v}" for k, v in sorted(self.counters.items()) if v)

    def timeout(self, stage: Any) -> Any:
        """Seconds for a stage: the configured one, never above the run-away cap (solve 300, verify 180)."""
        base = TIMEOUT_BASE.get(stage, stage)
        timeouts = self.cfg.get("timeouts", {})
        value = timeouts.get(stage) or timeouts.get(base)
        cap = {**TIMEOUT_CAP, **self.cfg.get("timeout_caps", {})}.get(base)
        if value and cap:
            return min(value, cap)
        return value or cap or 600

    def guards(self, stage: Any) -> Any:
        """{'effort':..., 'max_budget_usd':...} for llm.run, by stage; {} when config "llm_guards" is false."""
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

    # ---------- Telegram ----------
    def fetch(self, chat: Any, limit: Any) -> Any:
        res = self.tg.call("list_messages", {"chat_id": chat, "limit": limit})
        if isinstance(res, dict):
            return res.get("results", [])
        self.check_access(chat, res)
        return []

    FORBIDDEN = ("ChannelForbidden", "ChatForbidden")

    def is_me(self, chat: Any) -> Any:
        """True for the drafts chat. The config may hold a numeric supergroup id (an int) while the database
        and the commands read from it carry chat ids as text, so `chat == self.me` was always false there
        (2026-11-16: `.send` raised KeyError('send') in the owner's drafts group)."""
        return str(chat) == str(self.me)

    def check_access(self, chat: Any, error: Any) -> Any:
        """A watched group that cannot be read: if Telegram says the account was removed (or the group is
        gone), stop watching it and tell the owner (owner decision of 2026-11-09: the account had been
        removed from Kimyo_Sertifikat_Chat for a day before anyone noticed). Any other error, such as a
        network fault, leaves the group watched."""
        if self.is_me(chat) or chat not in self.rt.chats:
            return
        checked = getattr(self, "access_checked", {})
        self.access_checked = checked
        if time.time() - checked.get(chat, 0) < 300:  # at most one look every five minutes
            return
        checked[chat] = time.time()
        try:
            info = self.tg.call("get_chat", {"chat_id": chat})
        except McpError as e:
            log.warning(
                "%s: unreadable (%s) and its state is unknown: %s", chat, str(error)[:80], e
            )
            return
        kind = info.get("type") if isinstance(info, dict) else None
        if kind not in self.FORBIDDEN:
            log.warning(
                "%s: unreadable (%s), but the chat is %s: kept", chat, str(error)[:80], kind
            )
            return
        del self.rt.chats[chat]
        self.rt.save()
        log.warning("%s: the account was removed (%s): no longer watched", chat, kind)
        try:
            self.send(
                self.me,
                f"⚠️ **{chat}**: hisobingiz guruhdan chiqarilgan yoki guruh yopilgan. "
                f"Guruh kuzatuvdan avtomatik olindi, tarix saqlanadi.\n\n"
                f"Qayta qo'shish (yana a'zo bo'lgach): `.add {chat}`",
            )
        except McpError as e:
            log.warning("%s: removal notice not sent: %s", chat, e)

    def download(self, chat: Any, msg_id: Any) -> Any:
        path = self.data / "media" / f"{chat}_{msg_id}.jpg"
        if not path.exists():
            self.tg.call(
                "download_media", {"chat_id": chat, "message_id": msg_id, "file_path": str(path)}
            )
        if not path.exists():
            raise NoMedia(f"download of {chat}/{msg_id} produced no file")
        try:
            with open(path, "rb") as f:
                f.read(1)
        except PermissionError:
            # Written by a Telegram server process that runs with higher privileges than this
            # service (it was started from an elevated session). Drop the file so a server
            # started normally can fetch it again.
            try:
                path.unlink()
            except OSError:
                pass
            raise McpError(
                f"downloaded file is not readable by this service: {path.name}; "
                "the shared Telegram server runs elevated, restart it"
            ) from None
        return path

    def send(
        self,
        chat: Any,
        text: Any,
        reply_to: Any = None,
        photo: Any = None,
        photos: Any = None,
        reply_chat: Any = None,
    ) -> Any:
        """Send rich text, with each drawing embedded where the text refers to it.

        photos: {figure number: png}; `photo` is figure 1. In each part the figures it shows are
        renumbered p1, p2 ... in the order they appear, as the server numbers the uploads.
        The server reports failures as plain text, not as errors, so anything that is not an
        explicit {"sent": true} counts as a failure.
        """
        photos = dict(photos or {})
        if photo:
            photos.setdefault(1, photo)
        ids = []
        for part in split_message(text):
            shown = [
                n
                for n in dict.fromkeys(int(x) for x in re.findall(r"tg://photo\?id=f(\d+)", part))
                if n in photos
            ]
            for k, n in enumerate(shown, 1):
                part = part.replace(f"tg://photo?id=f{n})", f"tg://photo?id=p{k})")
            part = re.sub(
                r"!\[[^\]]*\]\(tg://photo\?id=f\d+\)\n*", "", part
            )  # a picture we do not have
            args = {"chat_id": chat, "text": part, "photos": [str(photos[n]) for n in shown]}
            if reply_to:
                args["reply_to"] = reply_to
                if (
                    reply_chat is not None
                ):  # DM copy: a reply to a message of the group (Quote&Reply)
                    args["reply_chat_id"] = reply_chat
            res = self.post(chat, "send_rich_message", args)
            if not (isinstance(res, dict) and res.get("sent") is True):
                raise McpError(f"not sent: {str(res)[:300]}")
            if args["photos"] and res.get("photos") != len(args["photos"]):
                log.warning(
                    "%s: %s drawings uploaded but Telegram embedded %s",
                    chat,
                    len(args["photos"]),
                    res.get("photos"),
                )
            log.info(
                "%s: sent message %s, blocks=%s", chat, res.get("message_id"), res.get("blocks")
            )
            ids.append(res.get("message_id"))
        return ids

    def group_rules(self, chat: Any) -> Any:
        """Slow mode and reaction permission of a watched group; no limits for anything else."""
        return (
            self.rules.get(chat)
            if chat in self.rt.chats and not self.is_me(chat)
            else grouprules.NO_LIMITS
        )

    def send_gap(self, chat: Any) -> Any:
        """Seconds between two messages to `chat`: config "send_gap_seconds" wins over the group's slow mode."""
        configured = self.cfg.get("send_gap_seconds", {})
        if str(chat) in configured:
            return configured[str(chat)]
        slow = self.group_rules(chat)["slow"]
        return slow + SLOW_MODE_MARGIN if slow else 0

    def post(self, chat: Any, tool: Any, args: Any, **kw: Any) -> Any:
        """One message to a chat, no sooner than the chat's send_gap() after the
        last attempt: a failed send may still have reached Telegram, so it starts the gap too."""
        gap = self.send_gap(chat)
        original = args
        if tool in ("send_rich_message", "send_album", "send_file") and self.cfg.get(
            "jpeg_pages", True
        ):
            args = dict(args)
            for key in ("photos", "file_paths"):
                if args.get(key):
                    args[key] = [jpeg_for(x) for x in args[key]]
            if args.get("file_path"):
                args["file_path"] = jpeg_for(args["file_path"])
        while True:
            with self.tg_lock:  # one send at a time, whatever the group
                wait = self.last_send.get(chat, 0) + gap - time.time()
                if wait <= 0:
                    try:
                        res = self.tg.call(tool, args, **kw)
                        if (
                            isinstance(res, str) and rejected.MARK in res
                        ):  # DECISION-020: observe, change nothing
                            rejected.keep(self.data, chat, tool, original, args, res)
                        return res
                    except McpError as e:
                        if rejected.MARK in str(e):
                            rejected.keep(self.data, chat, tool, original, args, e)
                        raise
                    finally:
                        self.last_send[chat] = time.time()
            time.sleep(wait)  # the gap is waited outside the lock: other groups keep sending

    def send_files(self, chat: Any, photos: Any) -> Any:
        """After an answer: the DXF of every site plan in it, as files AutoCAD opens."""
        for n, png in sorted((photos or {}).items()):
            dxf = Path(png).with_suffix(".dxf")
            if dxf.exists():
                res = self.post(
                    chat,
                    "send_file",
                    {
                        "chat_id": chat,
                        "file_path": str(dxf),
                        "caption": "AutoCAD uchun DXF: yo'llar alohida qatlamlarda "
                        "(YOL_OQI, YOL, TROTUAR), 1 birlik = 1 m",
                    },
                )
                log.info("%s: sent DXF %s: %s", chat, dxf.name, str(res)[:120])

    @staticmethod
    def page_figures(photos: Any) -> Any:
        """The pictures for the notebook pages: the pencil version of a figure where there is one."""
        out = {}
        for n, p in (photos or {}).items():
            hand = Path(p).with_name(Path(p).stem + "_hand.png")
            out[n] = hand if hand.exists() else p
        return out

    def handwritten_pages(self, chat: Any, text: Any, photos: Any = None, key: Any = None) -> Any:
        """The answer as handwritten notebook pages (PNG paths); [] when switched off or on any error."""
        self.last_fallbacks = []
        if not self.cfg.get("handwrite"):
            return []
        try:
            stem = (
                self.data / "handwrite" / f"{str(chat).lstrip('@-')}_{key or 0}_{int(time.time())}"
            )
            stem.parent.mkdir(exist_ok=True)
            with self.render_lock:  # handwrite.FALLBACKS and matplotlib are shared, not thread-safe
                known = len(handwrite.FALLBACKS)
                pages = handwrite.render(
                    text,
                    stem,
                    date=datetime.now().strftime("%d.%m.%Y"),
                    figures=self.page_figures(photos),
                    seed=int(key or 0) % 97,
                )
                self.last_fallbacks = handwrite.FALLBACKS[known:]
            for raw in self.last_fallbacks:
                log.warning(
                    "%s/%s: handwritten page shows a formula as plain text: %s",
                    chat,
                    key,
                    raw[:120],
                )
            return pages
        except Exception as e:
            log.warning("%s/%s: no handwritten pages: %s", chat, key, e)
            return []

    def send_answer(
        self,
        chat: Any,
        text: Any,
        reply_to: Any = None,
        photos: Any = None,
        prefix: Any = "",
        key: Any = None,
        reply_chat: Any = None,
    ) -> Any:
        """A rich answer opening with its handwritten pages as a carousel (decisions of 2026-11-04 and
        2026-11-05). A rich message holds at most MAX_RICH_PHOTOS pictures, drawings included: pages
        that do not fit follow in a reply. If the message with pages fails, the answer is sent again
        without them, so it is never lost."""
        photos = dict(photos or {})
        pages = self.handwritten_pages(chat, text, photos, key or reply_to)
        # the group's last solved problems under every group answer (2026-11-09); not in drafts or DMs
        group = (
            not self.is_me(chat) and chat in self.rt.chats and self.cfg.get("recent_block", True)
        )
        # the list of recent problems lives only where links survive (tests of 2026-11-09); the other groups
        # get the hashtag alone under a rich answer (DECISION-021)
        with_recent = group and recent.links_ok(self.cfg, chat)
        ids = recent.pick(self.store, chat) if with_recent else []
        if str(chat) in map(str, self.cfg.get("pages_only", [])):
            if getattr(
                self, "last_fallbacks", None
            ):  # the pages are all the reader gets: raw LaTeX must not go out
                raise UnrenderedPages(
                    f"formula drawn as plain text: {self.last_fallbacks[0][:120]}"
                )
            note = NOTES[language_of(text)] if self.cfg.get("ai_note", True) else ""
            ask = (
                REACTION_ASK[language_of(text)]
                if note and self.cfg.get("reaction_ask", False)
                else ""
            )  # DECISION-010
            if group:
                note = recent.caption(self.cfg, chat, text, ids, note, ask)
            elif ask:
                note = f"{note}" + chr(10) * 2 + ask if note else ask
            return self.send_pages_only(chat, pages, reply_to, caption=note)
        text = recent.unmark(text)
        inline = pages[: max(0, MAX_RICH_PHOTOS - len(photos))]
        rest = pages[len(inline) :]
        # with the pages on top, the message shows the answer and keeps the full text collapsed
        # (owner decision of 2026-11-09); a draft in Saved Messages stays whole for review
        shown = (
            recent.short_answer(text)
            if inline and not self.is_me(chat) and self.cfg.get("short_answers", True)
            else text
        )
        if with_recent:
            block = recent.rich_block(self.cfg, chat, ids)
            text, shown = recent.with_block(text, block), recent.with_block(shown, block)
        elif group:
            text, shown = (
                recent.with_block(text, recent.RICH_HASHTAG),
                recent.with_block(shown, recent.RICH_HASHTAG),
            )
        if (
            not self.is_me(chat)
            and self.cfg.get("reaction_ask", False)
            and NOTES[language_of(text)] in text
        ):
            # DECISION-010: a rich answer closes with the invitation too (after the AI note, so the note is
            # still the last quote that short_answer and with_block look for; not in drafts)
            ask = "\n\n" + REACTION_ASK[language_of(text)]
            text, shown = text.rstrip() + ask, shown.rstrip() + ask
        sent = None
        extra = (
            {} if reply_chat is None else {"reply_chat": reply_chat}
        )  # DM copies only: the group path is unchanged
        if inline:
            base = max(photos, default=0)
            marks = slideshow(base + 1, len(inline))
            try:
                sent = self.send(
                    chat,
                    f"{prefix}{marks}\n\n{shown}",
                    reply_to=reply_to,
                    photos={**photos, **{base + i: p for i, p in enumerate(inline, 1)}},
                    **extra,
                )
            except McpError as e:
                if reply_chat is not None:
                    raise  # a DM copy is never sent twice: the failed call may have arrived
                # a call that timed out may still have been delivered (kimyodan_masalalar_guruh 2643860, 2026-11-20):
                # sending the fallback then hit the group's slowmode, failed the whole job and solved the task a second time
                sent = self.find_sent(chat, reply_to)
                if sent:
                    log.warning(
                        "%s/%s: the send failed (%s) but the answer is in the chat: %s",
                        chat,
                        reply_to,
                        e,
                        sent,
                    )
                else:
                    log.warning(
                        "%s/%s: answer with handwritten pages failed, sending it without them: %s",
                        chat,
                        reply_to,
                        e,
                    )
                    rest = pages
        if sent is None:
            sent = self.send(chat, f"{prefix}{text}", reply_to=reply_to, photos=photos, **extra)
        if rest:
            self.send_pages(chat, rest, reply_to=sent[0] if sent and sent[0] else reply_to)
        return sent

    def find_sent(self, chat: Any, reply_to: Any, window: Any = 240) -> Any:
        """[id] of our own message in `chat` that replies to `reply_to` and is at most `window` seconds old, else None:
        what a send that timed out left behind. Any failure to look is "not found"."""
        if not reply_to:
            return None
        try:
            res = self.tg.call("list_messages", {"chat_id": chat, "limit": 15})
            found = res.get("results", []) if isinstance(res, dict) else []
        except Exception:
            return None
        for m in found:
            try:
                age = time.time() - datetime.fromisoformat(m["date"]).timestamp()
            except KeyError, ValueError, TypeError:
                continue
            if m.get("out") and m.get("reply_to") == reply_to and 0 <= age <= window:
                return [m["id"]]
        return None

    def send_pages_only(
        self, chat: Any, pages: Any, reply_to: Any = None, caption: Any = ""
    ) -> Any:
        """For groups whose guard bot removes rich messages: the pages as albums and nothing else.
        The tools do not return album ids, so ours are read back from the chat."""
        if not pages:
            raise McpError(
                f"{chat}: no handwritten pages and rich answers are removed here, nothing sent"
            )
        if self.cfg.get("combine_pages", True) and not handwrite.SPREAD:
            # every photo of an album counts as a message for flood guards: fewer, tiled pictures
            # (an open notebook is already two pages in one picture)
            with self.render_lock:
                pages = handwrite.combine(pages)
        listed: Callable[[], Any] = lambda: self.tg.call(
            "list_messages", {"chat_id": chat, "limit": 30}
        ).get("results", [])
        known = {m["id"] for m in listed()}
        for k in range(0, len(pages), 10):
            chunk = [str(p) for p in pages[k : k + 10]]
            args = {"chat_id": chat}
            if caption and k == 0:
                # the AI note under the first album, readable without opening the pages (2026-11-08)
                args["caption"] = caption
            if reply_to:
                args["topic_id"] = reply_to  # the server sends it as a reply to this message
            res = (
                self.post(chat, "send_file", {**args, "file_path": chunk[0]}, timeout=300)
                if len(chunk) == 1
                else self.post(chat, "send_album", {**args, "file_paths": chunk}, timeout=300)
            )
            if not str(res).startswith(
                ("File sent", "Album sent")
            ):  # failures come back as plain text
                raise McpError(f"{chat}: pages not sent: {str(res)[:200]}")
        mine = f"[id={self.cfg['my_user_id']}]"
        sent = sorted(
            m["id"] for m in listed() if m["id"] not in known and mine in m.get("sender", "")
        )
        log.info("%s/%s: sent %s pages as albums, messages %s", chat, reply_to, len(pages), sent)
        return sent

    def send_pages(self, chat: Any, pages: Any, reply_to: Any = None) -> Any:
        """Handwritten pages replying to `reply_to`: a carousel per 10 pictures, an album if that fails."""
        sent = 0
        for k in range(0, len(pages), 10):
            chunk = pages[k : k + 10]
            try:
                self.send(
                    chat,
                    f"{slideshow(1, len(chunk))}\n\nDaftar ko'rinishi, davomi",
                    reply_to=reply_to,
                    photos={i: p for i, p in enumerate(chunk, 1)},
                )
                sent += len(chunk)
                continue
            except McpError as e:
                log.warning("%s/%s: carousel failed, sending an album: %s", chat, reply_to, e)
            args = {"chat_id": chat, "caption": "Daftar ko'rinishi, davomi"}
            if reply_to:
                args["topic_id"] = reply_to  # the server sends it as a reply to this message
            try:
                if len(chunk) == 1:
                    res = self.post(
                        chat, "send_file", {**args, "file_path": str(chunk[0])}, timeout=300
                    )
                else:
                    res = self.post(
                        chat,
                        "send_album",
                        {**args, "file_paths": [str(p) for p in chunk]},
                        timeout=300,
                    )
            except McpError as e:
                log.warning("%s/%s: handwritten pages not sent: %s", chat, reply_to, e)
                break
            if not str(res).startswith(
                ("File sent", "Album sent")
            ):  # failures come back as plain text
                log.warning("%s/%s: handwritten pages not sent: %s", chat, reply_to, str(res)[:200])
                break
            sent += len(chunk)
        log.info("%s/%s: sent %s of %s handwritten pages", chat, reply_to, sent, len(pages))
        return sent

    def draft_card(self, chat: Any, msg_id: Any, reason: Any) -> Any:
        """The head of a draft in Saved Messages (owner decision of 2026-11-09): where and from whom in one
        line, the reason as a quote, the original as a hidden link, and the one command that sends it."""
        dm = str(chat).lstrip("-").isdigit()
        link = (
            f"tg://openmessage?user_id={chat}&message_id={msg_id}"
            if dm
            else f"https://t.me/{chat}/{msg_id}"
        )
        row = self.store.rows(chat, [msg_id])
        who = parse_sender(row[0]["sender"])[1] if row else ""
        where = "lichka" if dm else chat
        head = f"📝 **Qoralama** · {where}" + (f" · {who[:40]}" if who else "")
        return (
            f"{head}\n\n> {reason}\n\n[Asl xabar]({link}) · yuborish: shu xabarga `.send` deb reply qiling, "
            f"izoh bilan tuzatish: `.send izoh`\n\n"
        )

    UNSOLVED = {"cannot_solve": "yechib bo'lmadi", "need_clarification": "aniqlashtirish kerak"}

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

    def draft(
        self,
        chat: Any,
        msg_id: Any,
        reason: Any,
        text: Any,
        photo: Any = None,
        batch_ids: Any = (),
        photos: Any = None,
    ) -> Any:
        photos = dict(photos or {})
        if photo:
            photos.setdefault(1, photo)
        sent = self.send_answer(
            self.me, text, photos=photos, key=msg_id, prefix=self.draft_card(chat, msg_id, reason)
        )
        # kept so that `.send` can post exactly this answer later (the pages are drawn again then)
        self.store.record_sent(
            self.me, sent, "draft", chat, msg_id, batch_ids or [msg_id], text, figures_text(photos)
        )
        self.send_files(self.me, photos)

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
            scope = control.ME_COMMANDS if mine else set() if dm else control.GROUP_COMMANDS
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
                    # a private chat keeps only what looks like a problem; the owner's own messages keep
                    # no text, only their time (the half-hour rule); the rest is not stored at all
                    sid, _ = sender_of(m)
                    if sid == my_id:
                        m = dict(m, text="", media=None)
                    elif dmcopy.is_opt_out(m.get("text")) and self.store.dm_ever(sid):
                        # DECISION-018: someone we sent a copy to asks us to stop: never written to again
                        if not self.store.dm_optout_has(sid):
                            self.store.dm_optout_add(sid, "asked", m.get("text"))
                            self.count("dm_optout")
                            log.info("dm copies: %s asked to stop", sid)
                        continue
                    elif not dms.looks_like_a_task(m.get("text"), m.get("media")):
                        continue
                # a private chat seen for the first time: its newest messages are a student's question,
                # not history (a group's first look only remembers what was said before)
                fresh = dm and added and message_ts(m) >= added
                if (last is None and not fresh) or (
                    last is not None and m["id"] > last and added and message_ts(m) < added
                ):
                    # first run, or written before the group was added: context only, never answered
                    sid, _ = sender_of(m)
                    self.store.add(chat, m, my_id, status="me" if sid == my_id or mine else "done")
                elif last is None or m["id"] > last:
                    # only the owner's own account can give a command, and each kind only in its place
                    sid, _ = sender_of(m)
                    parsed = control.parse_command(m.get("text"))
                    is_cmd = sid in self.owners and parsed is not None and parsed[0] in scope
                    # a bot's post is kept as context but never reaches the model: group bots greet
                    # everyone who joins and post advertising, which only burned triage calls
                    chatter = (
                        not is_cmd
                        and not mine
                        and sid != my_id
                        and is_small_talk(m.get("text"), m.get("media"))
                    )
                    # a channel posting in its group (negative id): the admin's own quizzes and promotions,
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
        """The persistent retry queue (data_dir/retry.db), opened for one operation: no handle stays open."""
        db = retry.open_db(self.data / "retry.db")
        try:
            yield db
        finally:
            db.close()

    def retry_status(self, chat: Any, last_id: Any) -> Any:
        """'pending' | 'done' | 'dropped' | 'stale' | None for the batch whose last message is `last_id`."""
        with self.retry_db() as db:
            return retry.status_of(db, (chat, last_id))

    def retry_attempts(self, chat: Any, last_id: Any) -> Any:
        with self.retry_db() as db:
            row = db.conn.execute(
                "SELECT attempts FROM retry_queue WHERE chat=? AND last_msg_id=? AND kind='batch'",
                (chat, last_id),
            ).fetchone()
        return row["attempts"] if row else 0

    def stale_summary(self, now: Any = None) -> Any:
        """At most one counts-only message an hour about requests that went stale after a 2 h infra outage."""
        with self.retry_db() as db:
            text = retry.summary_for_stale(db, now or time.time())
        if text:
            self.send(self.me, text)
        return text

    def finish_batch(self, batch: Any, outcome: Any, detail: Any) -> Any:
        """End a request without running it: the messages are done, the reaction (if any) comes off."""
        chat, ids = batch[0]["chat"], [r["id"] for r in batch]
        self.store.finish(chat, batch[0]["sender_id"], ids, outcome, detail)
        held = self.reacting.pop((chat, ids[-1]), None)
        if held is not None:
            self.reactions.finish(chat, held, answered=False)

    def job_failed(self, batch: Any, error: Any) -> Any:
        """One job raised. R1: the error is classified and the retry is scheduled in the persistent queue
        (infra: 1, 3, 10, 30 min ... up to 2 h, then 'stale'; content: the old bounded tries, then 'failed')."""
        chat, ids = batch[0]["chat"], [r["id"] for r in batch]
        key = (chat, ids[-1])
        expected = isinstance(error, (llm.LLMError, McpError))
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
            dec = retry.record_failure(db, key, error, time.time())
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
        try:
            run()
        except Exception as e:  # any failure counts, so no request can loop forever
            self.job_failed(batch, e)
        else:
            if self.cfg.get("retry_queue", True):
                with self.retry_db() as db:
                    for r in batch:
                        retry.mark_done(db, (r["chat"], r["id"]))

    def due_jobs(self, jobs: Any) -> Any:
        """Jobs whose retry time has come (or that never failed). Pending ones wait; ones the queue gave up on
        while they waited (2 h of infra errors) are closed as 'stale' without running."""
        if not self.cfg.get("retry_queue", True):
            return jobs
        ready = []
        with self.retry_db() as db:
            due = {tuple(k[:2]) for k in retry.due(db, time.time())}
            states = {
                (b[0]["chat"], b[-1]["id"]): retry.status_of(db, (b[0]["chat"], b[-1]["id"]))
                for b, _ in jobs
            }
        for batch, run in jobs:
            key = (batch[0]["chat"], batch[-1]["id"])
            state = states[key]
            if state == retry.PENDING and key not in due:
                continue
            if state == retry.STALE:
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
        """groups: {chat: [(batch, run), ...]}. One worker thread per chat; at most `workers` run at once.
        A chat that still has a thread running is left for a later cycle (its jobs stay 'new'), so one chat's
        jobs never overlap and never run out of order. workers == 1 runs everything here, one after another."""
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
        """A pending group worth a look before it settles: a watched group (not Saved Messages, not a private
        chat), the service not paused, the sender not blocked."""
        if not self.cfg.get("pretriage", True) or self.rt.paused:
            return False
        chat, sender = group[0]["chat"], group[0]["sender_id"]
        return chat in self.rt.chats and not self.is_me(chat) and str(sender) not in self.rt.blocked

    def next_wake(self) -> Any:
        """Seconds until the event wait must end so the loop is awake exactly when a request is due for its look
        (`pretriage_delay` after its last message) or has settled (`settle_seconds`); None when nothing is
        pending or "exact_wake" is off. Before this the loop slept to the end of a 15 s wait, so a batch that
        had settled could start up to 15 s late."""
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
        """Start the look (photos downloaded, triage asked) for every pending request of a watched group that has
        been quiet for `pretriage_delay` seconds and is not ready yet; once per exact set of messages. When more
        messages follow, the set changes and the earlier look is simply not used."""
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
        except PreDone:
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
        """One pass: read the chats, then hand the ready jobs to the workers. wait=False (the service loop)
        returns at once while jobs run, so the next poll is not held up by a slow solve."""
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
                if str(b[0]["sender_id"]) in self.rt.blocked:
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

    def command(self, cmd: Any) -> Any:
        """Run one command of the owner: management ones from Saved Messages, the rest from a group."""
        chat = cmd["chat"]
        name, arg = control.parse_command(cmd["text"])
        if name in ("stat", "stats"):
            self.cmd_stat(cmd, arg)
            self.store.update(chat, cmd["id"], status="me")
            return
        if self.is_me(chat):
            if name == "send":
                answer = self.cmd_send(cmd, arg)
            elif name == "solve":
                answer = self.cmd_solve_link(arg)
            elif name == "mirror":
                answer = self.cmd_mirror(arg)
            else:
                answer = control.handle_me(self, cmd, name, arg)
            self.store.update(chat, cmd["id"], status="me")
            if answer:
                try:
                    self.send(self.me, answer, reply_to=cmd["id"])
                except (
                    McpError
                ) as e:  # the command has run: a failed confirmation must not run it again
                    log.warning("command .%s: the answer could not be sent: %s", name, e)
            log.info(
                "command .%s %s -> %s",
                name,
                arg[:60],
                " ".join((answer or "(no answer)").split())[:400],
            )
            return
        self.delete_command(cmd)
        if not cmd["reply_to"]:
            self.store.update(chat, cmd["id"], status="me")
            self.send(
                self.me,
                f"**tg-solver:** `.{name}` buyrug'i tegishli xabarga reply qilib yoziladi."
                f"\n\nBuyruq: https://t.me/{chat}/{cmd['id']}",
            )
            return
        {"solve": self.cmd_solve, "fix": self.cmd_fix, "undo": self.cmd_undo}[name](cmd, arg)
        self.store.update(chat, cmd["id"], status="me")

    def cmd_stat(self, cmd: Any, arg: Any) -> Any:
        """`.stat [N|bugun]` in Saved Messages or any watched group: the full statistics where it was
        written (owner decision of 2026-11-09), a short text and two pictures. In a group the command
        message is removed; in a page-only group the text goes as the album's caption."""
        mine = self.is_me(cmd["chat"])
        chat = (
            self.me if mine else cmd["chat"]
        )  # the drafts chat goes out as the config writes it (an int)
        if not mine:
            self.delete_command(cmd)
        try:
            days = stats.parse_period(arg)
        except ValueError:
            self.send(
                self.me,
                "Yozilishi: `.stat`, `.stat 7` yoki `.stat bugun`",
                reply_to=cmd["id"] if mine else None,
            )
            return
        data = stats.compute(self.store.db, self.cfg, list(self.rt.chats), days)
        out = self.data / "stats"
        out.mkdir(exist_ok=True)
        with self.render_lock:
            pictures = stats.render(data, out)
        text = stats.text(data)
        reply_to = cmd["id"] if mine else None
        if str(chat) in map(str, self.cfg.get("pages_only", [])):
            args = {"chat_id": chat, "file_paths": [str(p) for p in pictures], "caption": text}
            if len(pictures) > 1:
                res = self.post(chat, "send_album", args, timeout=300)
            else:
                res = self.post(
                    chat,
                    "send_file",
                    {"chat_id": chat, "file_path": str(pictures[0]), "caption": text},
                    timeout=300,
                )
            if not str(res).startswith(("File sent", "Album sent")):
                raise McpError(f"{chat}: statistics not sent: {str(res)[:200]}")
        else:
            self.send(
                chat,
                f"{slideshow(1, len(pictures))}\n\n{text}",
                reply_to=reply_to,
                photos={i: p for i, p in enumerate(pictures, 1)},
            )
        log.info("%s: statistics sent (%s)", chat, "all" if days is None else f"{days} days")

    def own_reply(self, cmd: Any, name: Any) -> Any:
        """The service's own answer that the command replies to, or [] after telling the owner."""
        parts = self.store.sent(cmd["chat"], cmd["reply_to"], "reply")
        if not parts:
            self.send(
                self.me,
                f"**tg-solver:** `.{name}` faqat tizim yuborgan javobga reply qilib yoziladi. "
                f"Hech narsa o'zgartirilmadi.\n\nXabar: https://t.me/{cmd['chat']}/{cmd['reply_to']}",
            )
        return parts

    def correction(self, previous: Any, remark: Any) -> Any:
        return (
            f"this is a correction of your earlier reply. Fix what the remark says and keep what was right. "
            f"The owner's remark: {remark}\n<earlier_reply>\n{previous}\n</earlier_reply>"
        )

    def cmd_fix(self, cmd: Any, arg: Any) -> Any:
        """`.fix remark` as a reply to the service's answer: solve again with the remark, post a new answer."""
        parts = self.own_reply(cmd, "fix")
        if not parts:
            return
        if not arg:
            self.send(
                self.me,
                "**tg-solver:** `.fix` dan keyin nimani tuzatish kerakligini yozing, masalan "
                "`.fix javobni kasr ko'rinishida yoz`",
            )
            return
        first = parts[0]
        batch = self.store.rows(
            first["origin_chat"], [int(i) for i in first["batch_ids"].split(",")]
        )
        log.info("%s/%s command: fix reply %s", cmd["chat"], cmd["id"], first["msg_id"])
        self.process(
            batch,
            forced=True,
            owner_note=self.correction(first["text"], arg),
            target_id=first["target_id"],
        )

    def cmd_undo(self, cmd: Any, arg: Any) -> Any:
        """`.undo` as a reply to the service's answer: delete that answer, and nothing else."""
        for part in self.own_reply(cmd, "undo"):
            res = self.locked_call(
                "delete_message", {"chat_id": part["chat"], "message_id": part["msg_id"]}
            )
            if "error" in str(res).lower():
                raise McpError(
                    f"could not delete {part['chat']}/{part['msg_id']}: {str(res)[:160]}"
                )
            self.store.mark_deleted(part["chat"], part["msg_id"])
            log.info("%s/%s own reply deleted on command", part["chat"], part["msg_id"])

    def cmd_send(self, cmd: Any, arg: Any) -> Any:
        """`.send [remark]` as a reply to a draft in Saved Messages: post that answer in the group."""
        parts = self.store.sent(self.me, cmd["reply_to"], "draft") if cmd["reply_to"] else []
        if not parts:
            return "`.send` qoralama xabariga reply qilib yoziladi."
        d = parts[0]
        chat, target = d["origin_chat"], d["target_id"]
        ids = [int(i) for i in d["batch_ids"].split(",")]
        # a draft of an older build that is only the model's "nothing to solve" explanation, or has no text at
        # all, is not an answer: it must never reach a group (owner decision of 2026-11-17)
        job = self.store.db.execute(
            "SELECT outcome FROM jobs WHERE chat=? AND msg_ids=? ORDER BY job DESC LIMIT 1",
            (chat, d["batch_ids"]),
        ).fetchone()
        if not (d["text"] or "").strip() or (
            job and job["outcome"] in ("draft_cannot_solve", "draft_need_clarification")
        ):
            return (
                "Bu qoralama javob emas (yechib bo'lmadi yoki aniqlashtirish matni), guruhga yuborilmaydi. "
                "Qayta yechish: asl xabarga `.solve izoh` deb reply qiling."
            )
        if arg:
            self.process(
                self.store.rows(chat, ids),
                forced=True,
                owner_note=self.correction(d["text"], arg),
                target_id=target,
            )
            return "Izoh bo'yicha qayta yechildi; natija tekshiruvdan o'tsa guruhga ketdi, aks holda yangi qoralama keldi."
        photos = {n: p for n, p in figures_of(d["figure"]).items() if Path(p).exists()}
        sent = self.send_answer(chat, d["text"], reply_to=target, photos=photos)
        self.store.record_sent(
            chat, sent, "reply", chat, target, ids, d["text"], figures_text(photos)
        )
        self.store.finish(chat, 0, ids, "replied", "sent from a draft on command", d["text"])
        return f"Guruhga yuborildi: https://t.me/{chat}/{target}"

    def cmd_mirror(self, arg: Any) -> Any:
        """`.mirror add @user [label]`, `.mirror del @user`, `.mirror list`: the live mirror list (no restart)."""
        word, _, rest = (arg or "").strip().partition(" ")
        who, _, label = rest.strip().partition(" ")
        if word.lower() == "add" and who:
            return mirror.add_user(self.data, who, label)
        if word.lower() in ("del", "rm") and who:
            return mirror.remove_user(self.data, who)
        if word.lower() in ("list", ""):
            return (
                "**Media nusxalanadigan odamlar:**"
                + "\n\n"
                + mirror.describe(self.data, self.cfg.get("mirror") or [])
            )
        return "Yozilishi: `.mirror add @user [nom]`, `.mirror del @user`, `.mirror list`"

    def cmd_solve_link(self, arg: Any) -> Any:
        """`.solve https://t.me/group/123 [instruction]` written in Saved Messages: the same as `.solve` as a reply in the
        group, without writing anything there (owner request of 2026-11-20). Only a watched group."""
        link = control.parse_message_link(arg)
        if link is None:
            return "Yozilishi: `.solve https://t.me/guruh/123 [ko'rsatma]`"
        chat, target, note = link
        watched = {str(c).lower(): c for c in self.rt.chats}
        if chat.lower() not in watched:
            return f"`{chat}` kuzatiladigan guruhlar ro'yxatida yo'q (`.list`)."
        chat = watched[chat.lower()]
        log.info("%s/%s command from Saved: solve, note=%r", chat, target, note)
        self.cmd_solve({"chat": chat, "id": 0, "reply_to": target}, note)
        return (
            f"Yechish bajarildi: https://t.me/{chat}/{target}. Natija tekshiruvdan o'tsa guruhga ketdi, "
            f"aks holda qoralama sifatida shu yerga keladi."
        )

    def cmd_solve(self, cmd: Any, note: Any) -> Any:
        """`.solve [instruction]` written by the owner as a reply: solve the replied-to message now."""
        chat, target = cmd["chat"], cmd["reply_to"]
        res = self.tg.call(
            "get_message_context", {"chat_id": chat, "message_id": target, "context_size": 6}
        )
        found = res.get("results", []) if isinstance(res, dict) else []
        centre = next((m for m in found if m.get("id") == target), None)
        if centre is None:
            raise McpError(f"message {chat}/{target} not found: {str(res)[:200]}")
        when = datetime.fromisoformat(centre["date"]).timestamp()
        ids = []
        for m in found:
            raw = dict(m, sender=f"{m.get('sender', '')} [id={m.get('sender_id', 0)}]")
            self.store.add(
                chat, raw, self.cfg["my_user_id"], status="done"
            )  # keeps rows already known
            near = (
                abs(datetime.fromisoformat(m["date"]).timestamp() - when)
                <= COMMAND_NEIGHBOUR_SECONDS
            )
            if m["id"] == target or (
                m.get("sender_id") == centre.get("sender_id") and near and m["id"] != cmd["id"]
            ):
                ids.append(m["id"])
        for row in self.store.rows(chat, ids):  # old messages come without a media label
            if row["media"] is None:
                try:
                    self.download(chat, row["id"])
                    self.store.update(chat, row["id"], media="photo")
                except NoMedia:
                    pass
        log.info("%s/%s command: solve %s, note=%r", chat, cmd["id"], ids, note)
        self.process(self.store.rows(chat, ids), forced=True, owner_note=note, target_id=target)

    def delete_command(self, cmd: Any) -> Any:
        """Remove the owner's `.solve` message from the group once it has been picked up.

        This is the only thing the service ever deletes, so it re-checks that the message is
        the owner's own command before touching it. A failed delete never blocks the solving.
        """
        key = (cmd["chat"], cmd["id"])
        mine = cmd["sender_id"] in self.owners and cmd["status"] == "cmd"
        parsed = control.parse_command(cmd["text"])
        if (
            not self.cfg.get("delete_command", True)
            or key in self.deleted
            or not mine
            or self.is_me(cmd["chat"])
            or parsed is None
            or parsed[0] not in control.GROUP_COMMANDS
        ):
            return
        self.deleted.add(key)
        try:
            res = self.locked_call(
                "delete_message", {"chat_id": cmd["chat"], "message_id": cmd["id"]}
            )
            failed = "error" in str(res).lower()  # the server reports failures as text
            log.log(
                logging.WARNING if failed else logging.INFO,
                "%s/%s command message %s: %s",
                cmd["chat"],
                cmd["id"],
                "NOT deleted" if failed else "deleted",
                str(res)[:160],
            )
        except McpError as e:
            log.warning("%s/%s command message not deleted: %s", cmd["chat"], cmd["id"], e)

    def check_survival(self, now: Any = None) -> Any:
        """Owner, 2026-12-08: is each answer in a "survival_check" chat still there 10 minutes later? A removed one
        is reported in Saved Messages; a second removal in a row turns that chat to drafts only."""
        chats = [c for c in self.cfg.get("survival_check", []) if c in self.rt.chats]
        for chat, msg_id in survival.due(self.store.db, chats, now):
            try:
                res = self.tg.call("get_messages", {"chat_id": chat, "message_ids": [msg_id]})
            except Exception as e:  # unknown is not "removed": look again at the next poll
                log.warning("%s/%s: survival not checked: %s", chat, msg_id, e)
                continue
            alive = not survival.gone(res, msg_id)
            twice = survival.record(self.store.db, chat, msg_id, alive, now)
            log.info(
                "%s/%s: answer %s after 10 min", chat, msg_id, "still there" if alive else "REMOVED"
            )
            if alive:
                continue
            self.count("answers_removed")
            note = f"**tg-solver: javob guruhdan o'chirildi**\n\n{chat}, xabar {msg_id} (10 daqiqa ichida)."
            if twice:
                self.rt.chats[chat]["live"] = False
                self.rt.save()
                note += f"\n\nKetma-ket 2-marta: {chat} faqat qoralama rejimiga o'tkazildi. Qaytarish: `.live on {chat}`"
            try:
                self.send(self.me, note)
            except Exception as e:
                log.warning("removal of %s/%s not reported: %s", chat, msg_id, e)

    def report_failure(self, key: Any, error: Any) -> Any:
        """Tell the owner in Saved Messages that a request was given up on."""
        chat, msg_id = key
        try:
            self.send(
                self.cfg["drafts_chat"],
                f"**tg-solver: so'rov bajarilmadi**\n\nXabar: https://t.me/{chat}/{msg_id}\n\n"
                f"Xato: `{str(error)[:300]}`",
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

    def language(self, chat: Any) -> Any:
        return self.cfg.get("languages", {}).get(str(chat), "uz")

    def ask(self, chat: Any, msg_id: Any, stage: Any, model: Any, *args: Any) -> Any:
        """llm.run, with what the call spent written down even when it fails. Run-away guards (effort, budget)
        come from the stage (T1); the usage read is per thread, so parallel jobs never book each other's cost."""
        llm.record_usage(None)
        try:
            return llm.run(model, *args, **self.guards(stage))
        finally:
            used = llm.usage_here()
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
                raise PreDone()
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
            # its own window is 2 h from the first failure (retry.STALE_AFTER), so the age gate must not end it earlier
            retrying = (
                cfg.get("retry_queue", True) and self.retry_status(chat, ids[-1]) == retry.PENDING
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
            raise PreDone()  # the real run joins the answer to its question: nothing to look at ahead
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
            except NoMedia:  # removed from the group (by its sender, an admin or a guard bot)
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
            res = langcheck.resolve_language(
                cfg.get("languages", {}).get(str(chat)), [r["text"] for r in batch if r["text"]]
            )
            expected = res.lang
            if not pre:  # a look ahead must not count twice in the language statistics
                self.lang.note_resolved(res)
            directive = langcheck.language_directive(expected)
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
            raise PreDone()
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
            lp = langcheck.lint_language(message, expected)
            self.lang.note_lint(lp)
            if lp:
                self.lang.bump("fix_called")
                try:
                    candidate = ask(
                        "lang_fix",
                        models.get("lang_fix", "sonnet"),
                        langcheck.lang_fix_system(expected),
                        langcheck.lang_fix_user(lp, message),
                        langcheck.LANG_FIX_SCHEMA,
                        (),
                        self.timeout("lang_fix"),
                    )["message"]
                except llm.LLMError as e:
                    log.warning("%s/%s: lang_fix failed: %s", chat, ids, e)
                    candidate = None
                lp = langcheck.lint_language(candidate, expected) if candidate else lp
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
        except UnrenderedPages as e:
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
        except llm.LLMError as e:
            log.warning("%s: assume-and-state call failed: %s", chat, e)
            self.count("assumed_failed")
            return None
        if alt.get("status") != "solved" or not (alt.get("message") or "").strip():
            self.count("assumed_failed")
            return None
        return alt

    def confirm(
        self,
        chat: Any,
        target: Any,
        ids: Any,
        text: Any,
        solved: Any,
        done: Any,
        ask: Any,
        chat_text: Any,
        paths: Any,
        language: Any,
        to_saved: Any,
    ) -> Any:
        """The person asked whether their solution is right and it is (decision of 2026-11-08): a short
        confirmation goes out as plain text, but only after the checker agrees the solution is correct."""
        cfg = self.cfg
        verdict = ask(
            "verify",
            cfg["models"]["verify"],
            prompt("verify") + CHECK_IN.get(language, ""),
            f"{chat_text}\n\nMode: confirm\n<solution>\nTask as read: {solved['problem_statement']}\n"
            f"Final answer: {solved['final_answer']}\n\n{text}\n</solution>\n\n"
            "No drawing accompanies this reply; set figure_ok to true and bad_figures to [].",
            VERIFY_SCHEMA,
            paths,
            self.timeout("verify"),
        )
        if solved.get("reading_changed"):
            reason = "shart o'zgartirildi: model rasmdagi yozuvni boshqacha o'qib tekshirdi"
        elif verdict["verdict"] != "correct" or not verdict.get("statement_matches", True):
            reason = f"tasdiq tekshiruvdan o'tmadi: {verdict['verdict']}. {verdict['issues']}"
        elif "<earlier_answer>" in chat_text and verdict.get("contradicts_earlier"):
            reason = f"guruhdagi oldingi javobga zid: {verdict['issues']}"
        elif solved["confidence"] < self.rt.min_confidence:
            reason = f"ishonch past: {solved['confidence']} (chegara {self.rt.min_confidence})"
        elif to_saved:
            reason = "replay rejimi (tasdiq tekshiruvdan o'tdi)"
        elif not self.rt.is_live(chat):
            reason = "qoralama rejimi (tasdiq tekshiruvdan o'tdi)"
        else:
            reason = ""
        if cfg.get("ai_note", True):
            text = with_note(text)
        if reason:
            self.draft(chat, target, reason, text, batch_ids=ids)
            return done("draft", reason, text)
        sent = self.send(chat, text, reply_to=target)
        self.store.record_sent(chat, sent, "reply", chat, target, ids, text, None)
        return done("confirmed", solved["final_answer"], text)

    def health_tick(self, now: Any = None) -> Any:
        """R2: once per poll. Alerts and the 09:00 (Tashkent) report go to drafts_chat as plain notices; a failure
        here is logged and never breaks the loop. Returns the messages that were due."""
        if self.monitor is None or not self.cfg.get("health", True):
            return []
        try:
            return self.monitor.tick(now or time.time(), lambda text: self.send(self.me, text))
        except Exception as e:
            log.warning("health tick failed: %s", e)
            return []

    def replay(self, chat: Any, ids: Any) -> Any:
        my_id = self.cfg["my_user_id"]
        msgs = sorted(self.fetch(chat, 200), key=lambda m: m["id"])
        for m in msgs:
            sid, _ = sender_of(m)
            self.store.add(chat, m, my_id, status="me" if sid == my_id else "done")
        rows = self.store.db.execute(
            f"SELECT * FROM messages WHERE chat=? AND id IN ({','.join('?' * len(ids))}) ORDER BY id",
            (chat, *ids),
        ).fetchall()
        if len(rows) != len(ids):
            sys.exit(f"only {len(rows)} of {len(ids)} messages found in the last 200")
        self.process(rows, to_saved=True)


def slideshow(first: Any, count: Any) -> Any:
    """Pictures first, first+1, ... as a swipeable block; a single picture needs no carousel."""
    pictures = "\n".join(f"![](tg://photo?id=f{first + i})" for i in range(count))
    return pictures if count == 1 else f"<tg-slideshow>\n{pictures}\n</tg-slideshow>"


def figures_text(photos: Any = None, photo: Any = None) -> Any:
    """{1: path, 2: path} as stored with a posted message: '1=path;2=path'."""
    photos = dict(photos or {})
    if photo:
        photos.setdefault(1, photo)
    return ";".join(f"{n}={p}" for n, p in sorted(photos.items())) or None


def figures_of(text: Any) -> Any:
    """The inverse of figures_text; also reads the single path stored before there were several."""
    out = {}
    for item in (text or "").split(";"):
        n, sep, path = item.partition("=")
        if sep and n.isdigit():
            out[int(n)] = path
        elif item:
            out[1] = item
    return out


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

    handlers: list[logging.Handler] = [
        RotatingFileHandler(
            svc.data / "service.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8"
        )
    ]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=handlers
    )

    if args.replay:
        return svc.replay(args.replay[0], [int(i) for i in args.replay[1:]])
    lock = single_instance(svc.data)  # noqa: F841 - held for the life of the process
    life = lifecycle.Lifecycle(svc.data)
    life.begin()  # reports how the previous run ended
    life.install()
    log.info(
        "started: chats=%s live=%s", list(svc.rt.chats), svc.rt.live
    )  # runtime list, not config's seed
    if not args.once:
        mirror.start(cfg, svc.data, svc.data / "state.db")  # its own thread and connections
    pruner = housekeeping.Pruner(svc.data, cfg)
    svc.monitor = health.Monitor(svc.data, svc.data / "state.db", drafts_chat=svc.me)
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
