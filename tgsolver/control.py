"""Remote control from Telegram: the owner's dot-commands and the settings they change.

Management commands are written in Saved Messages (nobody else sees them); commands about one
message (.solve, .fix, .undo) are written in the group as a reply to that message. Only the
owner's account can give any of them, and an unknown `.word` is not a command at all.
"""

import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from . import folders
from .i18n import text

GROUP_COMMANDS = {"solve", "fix", "undo", "stat", "stats"}
ME_COMMANDS = {
    "pause",
    "resume",
    "status",
    "live",
    "add",
    "list",
    "del",
    "conf",
    "stat",
    "stats",
    "help",
    "block",
    "unblock",
    "send",
    "solve",
    "mirror",
}
MAX_ARG_CHARS = 500
_COMMAND = re.compile(r"\.([a-z]+)(?:\s+(.*))?\Z", re.S | re.I)

HELP = """**tg-solver buyruqlari**

Saved Messages da yoziladi:

`.status` — holat va bugungi natijalar
`.pause` / `.resume` — to'xtatish va davom ettirish
`.live on|off [guruh]` — guruhga yuborish yoki faqat qoralama
`.list` — kuzatilayotgan guruhlar
`.add guruh` / `.del guruh` — guruh qo'shish va olib tashlash
`.conf [0..1]` — ishonch chegarasi
`.stat [kun|bugun]` — to'liq statistika: guruhlar jadvali va kunlar grafigi
`.block @user` / `.unblock @user` — odamga javob bermaslik
`.send [izoh]` — qoralamaga reply: uni guruhga yuborish
`.solve https://t.me/guruh/123 [ko'rsatma]` — guruhga hech narsa yozmasdan, shu xabarni yechish
`.mirror add @user [nom]` / `.mirror del @user` / `.mirror list` — media nusxalanadigan odamlar

Guruhda, xabarga reply qilib yoziladi:

`.solve [ko'rsatma]` — shu masalani yechish
`.fix izoh` — tizim javobini tuzatib, yangisini yuborish
`.undo` — tizim javobini o'chirish

Istalgan kuzatiladigan guruhda reply'siz:

`.stat [kun|bugun]` — to'liq statistika shu guruhga"""


def parse_command(text: Any) -> Any:
    """('name', 'argument') for a known command, else None. `.Solve x` and `.solve\\nx` both count."""
    m = _COMMAND.match((text or "").strip())
    if not m:
        return None
    name = m.group(1).lower()
    if name not in GROUP_COMMANDS | ME_COMMANDS:
        return None
    return name, (m.group(2) or "").strip()[:MAX_ARG_CHARS]


_LINK = re.compile(
    r"^(?:https?://)?(?:t\.me/)?@?([A-Za-z][A-Za-z0-9_]{2,31})[/\s]+(\d+)\S*\s*(.*)\Z", re.S | re.I
)


def parse_message_link(arg: Any) -> Any:
    """(chat, message id, note) from "https://t.me/guruh/123 izoh", "t.me/guruh/123" or "@guruh 123 izoh"; None
    for anything else (a private t.me/c/... link included)."""
    m = _LINK.match((arg or "").strip())
    if not m:
        return None
    return m.group(1), int(m.group(2)), m.group(3).strip()


def chat_name(raw: Any) -> Any:
    """'@Group', 't.me/Group', 'https://t.me/Group/12' -> 'Group'; None for anything else."""
    name = (
        re.sub(r"^(https?://)?t\.me/", "", (raw or "").strip(), flags=re.I)
        .lstrip("@")
        .split("/")[0]
    )
    return name if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{3,31}", name) else None


class Runtime:
    """Settings the owner changes from Telegram. Seeded from config.json once, then kept in a file."""

    def __init__(self, path: Path, cfg: dict[str, Any]) -> None:
        self.path = path
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
        else:
            data = {
                "paused": False,
                "live": bool(cfg.get("live", True)),
                "min_confidence": cfg.get("min_confidence", 0.5),
                "chats": {c: {"live": True} for c in cfg.get("chats", [])},
                "blocked": {},
            }
        self.paused, self.live = data["paused"], data["live"]
        self.min_confidence, self.chats, self.blocked = (
            data["min_confidence"],
            data["chats"],
            data["blocked"],
        )

    def save(self) -> Any:
        self.path.write_text(
            json.dumps(
                {
                    "paused": self.paused,
                    "live": self.live,
                    "min_confidence": self.min_confidence,
                    "chats": self.chats,
                    "blocked": self.blocked,
                },
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )

    def is_live(self, chat: Any) -> Any:
        return self.live and self.chats.get(chat, {}).get("live", True)

    def find_chat(self, raw: Any) -> Any:
        """A watched chat by the name the owner typed: '@Name', a t.me link, or the bare name."""
        name = (chat_name(raw) or (raw or "").strip().lstrip("@")).lower()
        return next((c for c in self.chats if c.lower() == name), None)


def _since(days: Any) -> Any:
    start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    return start - (days - 1) * 86400


def summary(svc: Any, days: Any = 1, chat: Any = None) -> Any:
    """Counts of what happened to requests in the last `days` days (today = 1)."""
    rows = svc.store.jobs_since(_since(days))
    rows = [r for r in rows if chat is None or r["chat"] == chat]
    out = {"replied": 0, "draft": 0, "ignored": 0, "failed": 0, "other": 0}
    for r in rows:
        o = r["outcome"]
        key = (
            "draft"
            if o.startswith("draft")
            else "replied"
            if o == "replied_assumed"
            else o
            if o in out
            else "other"
        )
        out[key] += 1
    out["total"] = len(rows)
    return out, rows


def _mode(svc: Any, chat: Any) -> Any:
    return text("control-mode-live" if svc.rt.is_live(chat) else "control-mode-draft")


def _when(ts: Any) -> str:
    return datetime.fromtimestamp(ts).strftime("%d.%m %H:%M") if ts else text("control-none")


def handle_me(svc: Any, cmd: Any, name: Any, arg: Any) -> Any:
    """Run one management command and return the text of the answer (None: say nothing)."""
    rt = svc.rt
    if name == "help":
        return HELP
    if name == "pause":
        rt.paused = True
        rt.save()
        return text("control-paused")
    if name == "resume":
        rt.paused = False
        rt.save()
        return text("control-resumed", count=svc.store.pending_count())
    if name == "conf":
        if arg:
            try:
                value = float(arg.replace(",", "."))
            except ValueError:
                value = -1
            if not 0 <= value <= 1:
                return text("control-conf-range")
            rt.min_confidence = value
            rt.save()
        return text("control-conf", value=rt.min_confidence)
    if name == "live":
        parts = arg.split()
        if not parts or parts[0].lower() not in ("on", "off"):
            return text("control-live-usage")
        on = parts[0].lower() == "on"
        if len(parts) > 1:
            chat = rt.find_chat(parts[1])
            if not chat:
                return text("control-unknown-group", chat=parts[1])
            rt.chats[chat]["live"] = on
            rt.save()
            answer = text("control-chat-mode", chat=chat, mode=_mode(svc, chat))
            return answer if rt.live or not on else answer + " " + text("control-global-off")
        rt.live = on
        rt.save()
        return text("control-live-on" if on else "control-live-off")
    if name == "list":
        if not rt.chats:
            return text("control-list-empty")
        lines = []
        for chat in rt.chats:
            counts, _ = summary(svc, 1, chat)
            lines.append(
                text(
                    "control-list-line",
                    chat=chat,
                    mode=_mode(svc, chat),
                    replied=counts["replied"],
                    when=_when(svc.store.last_activity(chat)),
                )
            )
        return text("control-list-title") + "\n\n" + "\n\n".join(lines)
    if name == "add":
        chat = chat_name(arg)
        if not chat:
            return text("control-add-usage")
        if rt.find_chat(chat):
            return text("control-already", chat=rt.find_chat(chat))
        if not svc.fetch(chat, 1):
            return text("control-not-found", chat=chat)
        rt.chats[chat] = {
            "live": True,
            "added": time.time(),
        }  # older messages are context, not requests
        rt.save()
        out = text("control-added", chat=chat, mode=_mode(svc, chat))
        if svc.cfg.get("watch_folder"):
            try:
                out += "\n\n" + folders.place(svc.tg, chat, svc.cfg["watch_folder"])
            except Exception as e:  # the group is watched either way; only the folder step failed
                out += "\n\n" + text("control-folder-failed", error=str(e)[:80])
        return out
    if name == "del":
        chat = rt.find_chat(arg)
        if not chat:
            return text("control-unknown-group", chat=arg or "?")
        del rt.chats[chat]
        rt.save()
        return text("control-removed", chat=chat)
    if name in ("block", "unblock"):
        if not arg:
            names = ", ".join(rt.blocked.values()) or text("control-empty")
            return text("control-blocked-list", names=names)
        who = svc.store.find_sender(arg.lstrip("@"))
        if who is None:
            return text("control-not-seen", arg=arg)
        sid, label = who
        if name == "block":
            if sid in svc.owners:
                return text("control-self-block")
            rt.blocked[str(sid)] = label
            key = "control-blocked"
        else:
            rt.blocked.pop(str(sid), None)
            key = "control-unblocked"
        rt.save()
        return text(key, label=label)
    if name == "status":
        counts, _ = summary(svc, 1)
        groups = ", ".join(f"{c} ({_mode(svc, c)})" for c in rt.chats) or text("control-none")
        return "\n\n".join(
            [
                text("control-status-title"),
                text(
                    "control-status-state",
                    state=text("control-state-paused" if rt.paused else "control-state-running"),
                ),
                text(
                    "control-status-mode",
                    mode=text("control-mode-live" if rt.live else "control-mode-draft"),
                ),
                text("control-status-groups", groups=groups),
                text(
                    "control-status-today",
                    replied=counts["replied"],
                    draft=counts["draft"],
                    ignored=counts["ignored"],
                    failed=counts["failed"],
                ),
                text("control-status-last", when=_when(svc.store.last_job())),
                text("control-status-conf", value=rt.min_confidence),
                text("control-status-queue", count=svc.store.pending_count()),
            ]
        )
    return None
