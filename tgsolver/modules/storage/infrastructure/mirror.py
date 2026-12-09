"""Copy every media a watched user sends in a private chat into the same account's Saved Messages.

Decision of 2026-11-01: the file is downloaded and sent again (not forwarded), into the Saved
Messages of the account that received it, with a short caption; private chats only.
A copy stays on disk under <data_dir>/mirror/<server>/.

It runs in its own thread with its own connections, so a long solve never delays a copy.
The first look at a chat only remembers its history: nothing sent before the start is copied.

A chat is read only when the server's event log shows a new message in it (owner decision of 2026-11-13):
reading every watched chat every 20 s took most of the account's history budget (FloodGate, 24 reads
per 30 s shared by every agent on the account) and made group reads wait, 431 times in 29 hours. Every
chat is still read on the first tick, after a server restart, an event gap or an error, every
`mirror_full_seconds`, while a copy waits for a retry, and always on a server without event tools.
"""

import json
import logging
import re
import threading
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, cast

from sqlalchemy import (
    Column,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    func,
    insert,
    select,
    update,
)

from tgsolver.modules.telegram.domain.mcp_protocol import McpError
from tgsolver.modules.telegram.domain.messages import sender_of
from tgsolver.modules.telegram.infrastructure.mcp_client import McpClient
from tgsolver.modules.telegram.infrastructure.watch import Watcher
from tgsolver.shared.db import Database

log = logging.getLogger("tg-solver.mirror")

metadata = MetaData()
mirror_rows = Table(
    "mirror",
    metadata,
    Column("server", String(255), primary_key=True),
    Column("chat", String(255), primary_key=True),
    Column("id", Integer, primary_key=True, autoincrement=False),
    Column("ts", Float),
    Column("media", Text),
    Column("text", Text),
    Column("status", Text),
    Column("tries", Integer, server_default="0"),
    Column("detail", Text),
)
# stickers are left out: a copy arrives as a bare .tgs/.webp file, not a sticker (decision 2026-11-01)
DOWNLOADABLE = re.compile(r"^(photo|voice|video_note|video|audio|gif|document)\b")
KIND_LABEL = {
    "photo": "rasm",
    "voice": "ovozli xabar",
    "video_note": "dumaloq video",
    "video": "video",
    "audio": "audio",
    "gif": "GIF",
    "sticker": "stiker",
    "document": "fayl",
}
MAX_TRIES = 3
CAPTION_LIMIT = 1000  # Telegram allows 1024 characters in a caption without Premium
DOWNLOADED = re.compile(r"Media downloaded to (.+?)\.?\s*$")


def find_message(obj: Any) -> Any:
    """The first types.Message in a raw_call result, whatever the wrapper around it."""
    if isinstance(obj, str):
        try:
            obj = json.loads(obj)
        except ValueError:
            return None
    if isinstance(obj, dict):
        if obj.get("_") == "types.Message":
            return obj
        for v in obj.values():
            found = find_message(v)
            if found:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = find_message(v)
            if found:
                return found
    return None


def attributes(message: Any) -> Any:
    """{attribute class: dict} of the document of a raw message ({} for a photo or a hidden document)."""
    doc = ((message or {}).get("media") or {}).get("document") or {}
    return {a.get("_", "").rsplit(".", 1)[-1]: a for a in doc.get("attributes") or []}


def ogg_seconds(path: Any) -> Any:
    """Length of an Ogg Opus file from the granule position of its last page (48 kHz); 0 when unreadable."""
    try:
        data = Path(path).read_bytes()
        at = data.rfind(b"OggS")
        return round(int.from_bytes(data[at + 6 : at + 14], "little") / 48000) if at >= 0 else 0
    except OSError, ValueError:
        return 0


# ---------- the live list (2026-11-20): users added without a restart ----------
USERS_FILE = "mirror_users.json"
_WHO = re.compile(r"^(?:https?://)?(?:t\.me/)?@?([A-Za-z][A-Za-z0-9_]{3,31})$|^(\d{5,15})$")


def parse_who(text: Any) -> Any:
    """('name' | 'id', value) from "@name", "name", "t.me/name" or a numeric id; None for anything else."""
    m = _WHO.match((text or "").strip())
    if not m:
        return None
    return ("name", m.group(1).lower()) if m.group(1) else ("id", int(m.group(2)))


def load_users(data_dir: Any) -> Any:
    try:
        return json.loads((Path(data_dir).expanduser() / USERS_FILE).read_text(encoding="utf-8"))
    except OSError, ValueError:
        return []


def save_users(data_dir: Any, users: Any) -> Any:
    path = Path(data_dir).expanduser() / USERS_FILE
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(users, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def add_user(data_dir: Any, who: Any, label: Any = "") -> Any:
    """Add one user to the live list; returns a short answer. The running mirror picks it up within one tick."""
    parsed = parse_who(who)
    if not parsed:
        return "Yozilishi: @username yoki raqamli ID."
    users = load_users(data_dir)
    key = parsed[1]
    if any(u["who"] == key for u in users):
        return f"{who} ro'yxatda allaqachon bor."
    users.append({"who": key, "label": label.strip()})
    save_users(data_dir, users)
    return f"{who} qo'shildi: bundan keyin yuborgan medialari Saved'ga ko'chiriladi (taxminan 20 soniyada ishga tushadi)."


def remove_user(data_dir: Any, who: Any) -> Any:
    parsed = parse_who(who)
    users = load_users(data_dir)
    left = [u for u in users if not parsed or u["who"] != parsed[1]]
    if len(left) == len(users):
        return f"{who} jonli ro'yxatda yo'q (config.json dagilar shu yerdan o'chirilmaydi)."
    save_users(data_dir, left)
    return f"{who} olib tashlandi."


def describe(data_dir: Any, static: Any = ()) -> Any:
    rows = [f"{e.get('label') or e['chat']} (config)" for e in static]
    rows += [f"{u.get('label') or u['who']} ({u['who']})" for u in load_users(data_dir)]
    return chr(10).join(f"- {r}" for r in rows) or "Ro'yxat bo'sh."


class MirrorError(RuntimeError):
    pass


def caption(label: Any, kind: Any, raw: Any, when: Any) -> Any:
    """'📎 Sevinch · 01.11 21:40 · shaxsiy chat · fayl: plan.dwg' and her text below, if any."""
    base = kind.split(":", 1)[0].split()[0]
    what = KIND_LABEL.get(base, base)
    if base == "document" and ":" in kind:
        what += ": " + kind.split(":", 1)[1].strip()
    head = f"📎 {label} · {when:%d.%m %H:%M} · shaxsiy chat · {what}"
    text = (raw.get("text") or "").strip()
    if text and text != "[empty]":
        head += "\n\n" + text
    return head if len(head) <= CAPTION_LIMIT else head[: CAPTION_LIMIT - 1] + "…"


def target_name(server: Any, chat: Any, msg_id: Any, kind: Any) -> Any:
    """Where to save: one folder per message. A document keeps its own file name, so Saved shows
    the name she sent (the downloader adds no extension to a document); photos and voice get
    theirs from the downloader."""
    folder = Path(server) / f"{chat}_{msg_id}"
    if kind.startswith("document:"):
        name = re.sub(r'[\/:*?"<>|\x00-\x1f]+', "_", kind.split(":", 1)[1]).strip(" ._")
        if name:
            stem, dot, ext = name.rpartition(".")
            if dot and stem and ext.isalnum() and len(ext) <= 8:
                return folder / (stem[:80].rstrip(" ._") + "." + ext.lower())
            return folder / name[:80]
    return folder / kind.split(":")[0].split()[0]


class Mirror:
    def __init__(
        self,
        entries: Any,
        data_dir: Any,
        db_path: Any,
        client: Any = McpClient,
        saved: Any = "me",
        events: Any = False,
        full_seconds: Any = 600,
        default_server: Any = None,
    ) -> None:
        """entries: [{"server": MCP server, "chat": user id, "user_id": int, "label": str}]."""
        self.entries = entries
        self.events, self.full_seconds = events, full_seconds
        self.watchers: dict[Any, Any] = {}
        self.root = Path(data_dir).expanduser() / "mirror"
        self.saved = saved
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = Database(db_path, metadata)
        self.clients: dict[Any, Any] = {}
        self.make_client = client
        self.static = list(entries)
        self.data_dir = Path(data_dir).expanduser()
        self.default_server = default_server or (entries[0]["server"] if entries else None)
        self.users_stamp: Any = None
        self.resolved: dict[Any, Any] = {}  # who -> entry (or None while it cannot be resolved)

    def client(self, server: Any) -> Any:
        if server not in self.clients:
            self.clients[server] = self.make_client(server)
        return self.clients[server]

    def watcher(self, server: Any) -> Any:
        """The event cursor of one server; a long-poll of 0 s, so a tick never waits for it."""
        if server not in self.watchers:
            self.watchers[server] = Watcher(
                lambda tool, args, timeout=120: self.client(server).call(
                    tool, args, timeout=timeout
                ),
                wait_seconds=0,
                full_sweep_seconds=self.full_seconds,
                sleep=lambda _s: None,
            )
        return self.watchers[server]

    def due(self, server: Any, entries: Any) -> Any:
        """The chats of `server` to read now: those with an event, and those with a copy still to retry."""
        chats = [str(e["chat"]) for e in entries]
        if not self.events:
            return set(chats)
        due = set(self.watcher(server).due(chats, None))
        return due | {c for c in chats if self.pending(server, c)}

    def close(self) -> Any:
        for c in self.clients.values():
            c.close()
        self.db.close()

    # ---------- state ----------
    def last_seen(self, server: Any, chat: Any) -> Any:
        with self.db.transaction() as tx:
            return tx.scalar(
                select(func.max(mirror_rows.c.id)).where(
                    mirror_rows.c.server == server, mirror_rows.c.chat == chat
                )
            )

    def remember_many(self, server: Any, chat: Any, items: Any) -> Any:
        """[(message, status)] seen in one pass: one transaction, so one commit per pass (not per message).
        INSERT OR IGNORE: an id already seen keeps its row."""
        with self.db.transaction() as tx:
            for m, status in items:
                ts = datetime.fromisoformat(m["date"]).timestamp() if m.get("date") else time.time()
                key = (
                    mirror_rows.c.server == server,
                    mirror_rows.c.chat == chat,
                    mirror_rows.c.id == m["id"],
                )
                if tx.rows(select(mirror_rows.c.id).where(*key)):
                    continue
                tx.run(
                    insert(mirror_rows).values(
                        server=server,
                        chat=chat,
                        id=m["id"],
                        ts=ts,
                        media=m.get("media") or "",
                        text=m.get("text") or "",
                        status=status,
                        tries=0,
                    )
                )

    def pending(self, server: Any, chat: Any) -> Any:
        with self.db.transaction() as tx:
            return [
                (r["id"], r["ts"], r["media"], r["text"], r["tries"])
                for r in tx.rows(
                    select(
                        mirror_rows.c.id,
                        mirror_rows.c.ts,
                        mirror_rows.c.media,
                        mirror_rows.c.text,
                        mirror_rows.c.tries,
                    )
                    .where(
                        mirror_rows.c.server == server,
                        mirror_rows.c.chat == chat,
                        mirror_rows.c.status == "todo",
                    )
                    .order_by(mirror_rows.c.id)
                )
            ]

    def mark(
        self, server: Any, chat: Any, msg_id: Any, status: Any, detail: Any = "", tried: Any = False
    ) -> Any:
        with self.db.transaction() as tx:
            tx.run(
                update(mirror_rows)
                .where(
                    mirror_rows.c.server == server,
                    mirror_rows.c.chat == chat,
                    mirror_rows.c.id == msg_id,
                )
                .values(
                    status=status,
                    detail=detail[:300],
                    tries=mirror_rows.c.tries + int(tried),
                )
            )

    # ---------- work ----------
    def refresh(self) -> Any:
        """Pick up the live list when its file changed: resolve new @names, drop the removed ones."""
        path = self.data_dir / USERS_FILE
        try:
            stamp = path.stat().st_mtime_ns
        except OSError:
            stamp = None
        if stamp == self.users_stamp and not any(v is None for v in self.resolved.values()):
            return
        self.users_stamp = stamp
        users = load_users(self.data_dir)
        wanted = {u["who"]: u for u in users}
        for who in list(self.resolved):
            if who not in wanted:
                gone = self.resolved.pop(who) or {}
                log.info("mirror: user %s removed from the live list", gone.get("user_id"))
        for who, u in wanted.items():
            if self.resolved.get(who):
                continue
            server = u.get("server") or self.default_server
            try:
                uid, name = self.resolve(server, who)
                self.resolved[who] = {
                    "server": server,
                    "chat": uid,
                    "user_id": uid,
                    "label": u.get("label") or name,
                }
                log.info("mirror: user %s added to the live list", uid)
            except Exception as err:  # not found now: tried again on the next tick
                self.resolved[who] = None
                log.warning(
                    "mirror: a configured user cannot be resolved yet: %s", type(err).__name__
                )
        self.entries = self.static + [e for e in self.resolved.values() if e]

    def resolve(self, server: Any, who: Any) -> Any:
        """(user id, display name) of an @name or numeric id."""
        if isinstance(who, int):
            return who, str(who)
        res = self.client(server).call("resolve_username", {"username": who})
        if isinstance(res, str):
            res = json.loads(res)
        data = res.get("data", res) if isinstance(res, dict) else {}
        if not isinstance(data, dict) or not data.get("id"):
            raise MirrorError(f"resolve_username: {str(res)[:120]}")
        return int(data["id"]), data.get("first_name") or who

    def tick(self) -> Any:
        self.refresh()
        by_server = defaultdict(list)
        for e in self.entries:
            by_server[e["server"]].append(e)
        due = {}
        for server, entries in by_server.items():
            try:
                due[server] = self.due(server, entries)
            except Exception as err:  # the event cursor failing must not stop the copies
                log.warning("%s: events unavailable, reading every chat: %s", server, err)
                due[server] = {str(e["chat"]) for e in entries}
        for e in self.entries:
            if str(e["chat"]) not in due[e["server"]]:
                continue
            try:
                self.check(e)
            except McpError as err:
                log.warning("%s/%s: telegram connection: %s", e["server"], e["chat"], err)
                self.client(e["server"]).close()
            except Exception:
                log.exception("%s/%s: mirror failed", e["server"], e["chat"])

    def check(self, e: Any) -> Any:
        server, chat, user = e["server"], str(e["chat"]), int(e["user_id"])
        tg = self.client(server)
        res = tg.call("list_messages", {"chat_id": e["chat"], "limit": 30})
        if isinstance(res, str) and res.startswith("No messages found"):
            res = {"results": []}  # no chat with her on this account yet
        if not isinstance(res, dict):
            raise McpError(f"list_messages: {str(res)[:200]}")
        msgs = sorted(res.get("results", []), key=lambda m: m["id"])
        last = self.last_seen(server, chat)
        if last is None and not msgs:
            # an empty chat has no history: mark it seen so her very first media is copied too
            self.remember_many(server, chat, [({"id": 0}, "history")])
        fresh = []
        for m in msgs:
            if last is not None and m["id"] <= last:
                continue
            sid, _ = sender_of(m)
            wanted = last is not None and sid == user and DOWNLOADABLE.match(m.get("media") or "")
            fresh.append((m, "todo" if wanted else "history" if last is None else "skip"))
        self.remember_many(server, chat, fresh)
        if last is None:
            log.info(
                "%s/%s: watching from message %s", server, chat, msgs[-1]["id"] if msgs else "-"
            )
        for msg_id, ts, media, text, tries in self.pending(server, chat):
            try:
                self.copy(tg, e, msg_id, ts, media, text)
                self.mark(server, chat, msg_id, "copied", tried=True)
                log.info("%s/%s: copied message %s (%s) to Saved", server, chat, msg_id, media)
            except MirrorError as err:
                status = "failed" if tries + 1 >= MAX_TRIES else "todo"
                self.mark(server, chat, msg_id, status, str(err), tried=True)
                log.warning(
                    "%s/%s: message %s not copied (try %s): %s",
                    server,
                    chat,
                    msg_id,
                    tries + 1,
                    err,
                )

    def copy(self, tg: Any, e: Any, msg_id: Any, ts: Any, media: Any, text: Any) -> Any:
        rel = target_name(e["server"], e["chat"], msg_id, media)
        (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
        res = str(
            tg.call(
                "download_media",
                {"chat_id": e["chat"], "message_id": msg_id, "file_path": str(self.root / rel)},
                timeout=600,
            )
        )
        m = DOWNLOADED.search(res)
        path = Path(m.group(1)) if m else None
        if not path or not path.is_file() or path.stat().st_size == 0:
            raise MirrorError(f"download: {res[:200]}")
        cap = caption(
            e.get("label") or str(e["chat"]), media, {"text": text}, datetime.fromtimestamp(ts)
        )
        self.deliver(tg, e, msg_id, media, path, cap)

    def send_file(self, tg: Any, path: Any, cap: Any, document: Any = False) -> Any:
        args = {"chat_id": self.saved, "file_path": str(path), "caption": cap}
        if document:
            args["force_document"] = (
                True  # a picture sent as a file stays a file (no recompression)
            )
        res = str(tg.call("send_file", args, timeout=600))
        if not res.startswith("File sent"):
            raise MirrorError(f"send: {res[:200]}")

    def deliver(self, tg: Any, e: Any, msg_id: Any, media: Any, path: Any, cap: Any) -> Any:
        """Send the downloaded file as the kind it arrived as (decision 2026-11-20: a copy must keep its kind:
        a file stays a file, a voice note stays a voice note with its length and waveform)."""
        kind = media.split(":")[0].split()[0]
        if kind == "document":
            return self.send_file(tg, path, cap, document=True)
        if kind not in ("voice", "audio", "video_note", "gif"):
            return self.send_file(tg, path, cap)
        try:
            raw = find_message(
                tg.call(
                    "raw_call",
                    {
                        "method": "messages.GetMessages",
                        "params": {"id": [{"_": "types.InputMessageID", "id": msg_id}]},
                    },
                )
            )
        except McpError:
            raw = None
        attrs = attributes(raw)
        audio, video = (
            attrs.get("DocumentAttributeAudio", {}),
            attrs.get("DocumentAttributeVideo", {}),
        )
        method: str | None = None
        params: dict[str, Any] | None = None
        if kind == "voice":
            params = {
                "chat_id": self.saved,
                "voice": str(path),
                "caption": cap,
                "duration": round(audio.get("duration") or 0) or ogg_seconds(path),
            }
            wave = (
                (audio.get("waveform") or {}).get("base64")
                if isinstance(audio.get("waveform"), dict)
                else None
            )
            if wave:
                params["waveform"] = {"_": "__bytes__", "base64": wave}
            method = "send_voice"
        elif kind == "audio":
            params = {
                "chat_id": self.saved,
                "audio": str(path),
                "caption": cap,
                "duration": round(audio.get("duration") or 0),
                "performer": audio.get("performer"),
                "title": audio.get("title"),
            }
            method = "send_audio"
        elif kind == "video_note":
            side = video.get("w") or 0
            params = {
                "chat_id": self.saved,
                "video_note": str(path),
                "duration": round(video.get("duration") or 0),
                "length": side or 384,
            }
            method = "send_video_note"
        elif kind == "gif":
            params = {
                "chat_id": self.saved,
                "animation": str(path),
                "caption": cap,
                "duration": round(video.get("duration") or 0),
                "width": video.get("w") or 0,
                "height": video.get("h") or 0,
            }
            method = "send_animation"
        tries: list[dict[str, Any]] = [cast(dict[str, Any], params)] + (
            [{k: v for k, v in cast(dict[str, Any], params).items() if k != "waveform"}]
            if "waveform" in cast(dict[str, Any], params)
            else []
        )
        for p in tries:
            try:
                res = tg.call(
                    "client_call",
                    {"method": method, "params": {k: v for k, v in p.items() if v is not None}},
                    timeout=600,
                )
                if isinstance(res, dict) and res.get("ok") is False:
                    raise McpError(str(res)[:200])
                return
            except McpError as err:
                log.warning(
                    "%s: %s of message %s failed (%s)", e["server"], method, msg_id, str(err)[:160]
                )
        log.warning("%s: message %s is copied as a plain file", e["server"], msg_id)
        self.send_file(tg, path, cap, document=kind == "audio")

    # ---------- thread ----------
    def run_forever(self, every: Any, stop: threading.Event) -> Any:
        while not stop.is_set():
            self.tick()
            stop.wait(every)


def start(cfg: Any, data_dir: Any, db_path: Any) -> Any:
    """Start the mirror thread (its list is the config entries plus the live list of mirror_users.json)."""
    entries = cfg.get("mirror") or []
    mirror = Mirror(
        entries,
        data_dir,
        db_path,
        events=cfg.get("mirror_events", True),
        full_seconds=cfg.get("mirror_full_seconds", 600),
        default_server=cfg.get("mcp_server"),
    )
    stop = threading.Event()
    threading.Thread(
        target=mirror.run_forever,
        args=(cfg.get("mirror_seconds", 20), stop),
        name="mirror",
        daemon=True,
    ).start()
    log.info(
        "mirror: started, config entries: %s",
        ", ".join(f"user {e['user_id']}@{e['server']}" for e in entries) or "none",
    )
    return mirror, stop


class SqlMirror:
    """The mirror list as MirrorPort."""

    def add_user(self, *args: Any, **kwargs: Any) -> Any:
        return add_user(*args, **kwargs)

    def remove_user(self, *args: Any, **kwargs: Any) -> Any:
        return remove_user(*args, **kwargs)

    def describe(self, *args: Any, **kwargs: Any) -> Any:
        return describe(*args, **kwargs)
