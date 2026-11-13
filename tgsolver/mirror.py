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
import logging
import re
import sqlite3
import threading
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from .mcp_client import McpClient, McpError
from .store import sender_of
from .watch import Watcher

log = logging.getLogger("tg-solver.mirror")

SCHEMA = """
CREATE TABLE IF NOT EXISTS mirror (
  server TEXT, chat TEXT, id INTEGER, ts REAL, media TEXT, text TEXT, status TEXT,
  tries INTEGER DEFAULT 0, detail TEXT, PRIMARY KEY (server, chat, id));
"""
# stickers are left out: a copy arrives as a bare .tgs/.webp file, not a sticker (decision 2026-11-01)
DOWNLOADABLE = re.compile(r"^(photo|voice|video_note|video|audio|gif|document)\b")
KIND_LABEL = {"photo": "rasm", "voice": "ovozli xabar", "video_note": "dumaloq video", "video": "video",
              "audio": "audio", "gif": "GIF", "sticker": "stiker", "document": "fayl"}
MAX_TRIES = 3
CAPTION_LIMIT = 1000        # Telegram allows 1024 characters in a caption without Premium
DOWNLOADED = re.compile(r"Media downloaded to (.+?)\.?\s*$")


class MirrorError(RuntimeError):
    pass


def caption(label, kind, raw, when):
    """'📎 Sevinch · 01.11 21:40 · shaxsiy chat · fayl: plan.dwg' and her text below, if any."""
    base = kind.split(":", 1)[0].split()[0]
    what = KIND_LABEL.get(base, base)
    if base == "document" and ":" in kind:
        what += ": " + kind.split(":", 1)[1].strip()
    head = f"📎 {label} · {when:%d.%m %H:%M} · shaxsiy chat · {what}"
    text = (raw.get("text") or "").strip()
    if text and text != "[empty]":
        head += "\n\n" + text
    return head if len(head) <= CAPTION_LIMIT else head[:CAPTION_LIMIT - 1] + "…"


def target_name(server, chat, msg_id, kind):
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
    def __init__(self, entries, data_dir, db_path, client=McpClient, saved="me", events=False, full_seconds=600):
        """entries: [{"server": MCP server, "chat": user id, "user_id": int, "label": str}]."""
        self.entries = entries
        self.events, self.full_seconds = events, full_seconds
        self.watchers = {}
        self.root = Path(data_dir).expanduser() / "mirror"
        self.saved = saved
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(db_path, timeout=30, check_same_thread=False)
        self.db.executescript(SCHEMA)
        self.clients = {}
        self.make_client = client

    def client(self, server):
        if server not in self.clients:
            self.clients[server] = self.make_client(server)
        return self.clients[server]

    def watcher(self, server):
        """The event cursor of one server; a long-poll of 0 s, so a tick never waits for it."""
        if server not in self.watchers:
            self.watchers[server] = Watcher(
                lambda tool, args, timeout=120: self.client(server).call(tool, args, timeout=timeout),
                wait_seconds=0, full_sweep_seconds=self.full_seconds, sleep=lambda _s: None)
        return self.watchers[server]

    def due(self, server, entries):
        """The chats of `server` to read now: those with an event, and those with a copy still to retry."""
        chats = [str(e["chat"]) for e in entries]
        if not self.events:
            return set(chats)
        due = set(self.watcher(server).due(chats, None))
        return due | {c for c in chats if self.pending(server, c)}

    def close(self):
        for c in self.clients.values():
            c.close()
        self.db.close()

    # ---------- state ----------
    def last_seen(self, server, chat):
        row = self.db.execute("SELECT max(id) FROM mirror WHERE server=? AND chat=?", (server, chat)).fetchone()
        return row[0]

    def remember(self, server, chat, m, status):
        ts = datetime.fromisoformat(m["date"]).timestamp() if m.get("date") else time.time()
        self.db.execute("INSERT OR IGNORE INTO mirror (server, chat, id, ts, media, text, status) VALUES (?,?,?,?,?,?,?)",
                        (server, chat, m["id"], ts, m.get("media") or "", m.get("text") or "", status))

    def pending(self, server, chat):
        return self.db.execute("SELECT id, ts, media, text, tries FROM mirror WHERE server=? AND chat=? "
                               "AND status='todo' ORDER BY id", (server, chat)).fetchall()

    def mark(self, server, chat, msg_id, status, detail="", tried=False):
        self.db.execute("UPDATE mirror SET status=?, detail=?, tries=tries+? WHERE server=? AND chat=? AND id=?",
                        (status, detail[:300], int(tried), server, chat, msg_id))

    # ---------- work ----------
    def tick(self):
        by_server = defaultdict(list)
        for e in self.entries:
            by_server[e["server"]].append(e)
        due = {}
        for server, entries in by_server.items():
            try:
                due[server] = self.due(server, entries)
            except Exception as err:              # the event cursor failing must not stop the copies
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
            finally:
                self.db.commit()

    def check(self, e):
        server, chat, user = e["server"], str(e["chat"]), int(e["user_id"])
        tg = self.client(server)
        res = tg.call("list_messages", {"chat_id": e["chat"], "limit": 30})
        if isinstance(res, str) and res.startswith("No messages found"):
            res = {"results": []}                       # no chat with her on this account yet
        if not isinstance(res, dict):
            raise McpError(f"list_messages: {str(res)[:200]}")
        msgs = sorted(res.get("results", []), key=lambda m: m["id"])
        last = self.last_seen(server, chat)
        if last is None and not msgs:
            # an empty chat has no history: mark it seen so her very first media is copied too
            self.remember(server, chat, {"id": 0}, "history")
        for m in msgs:
            if last is not None and m["id"] <= last:
                continue
            sid, _ = sender_of(m)
            wanted = last is not None and sid == user and DOWNLOADABLE.match(m.get("media") or "")
            self.remember(server, chat, m, "todo" if wanted else "history" if last is None else "skip")
        if last is None:
            log.info("%s/%s: watching from message %s", server, chat, msgs[-1]["id"] if msgs else "-")
        self.db.commit()
        for msg_id, ts, media, text, tries in self.pending(server, chat):
            try:
                self.copy(tg, e, msg_id, ts, media, text)
                self.mark(server, chat, msg_id, "copied", tried=True)
                log.info("%s/%s: copied message %s (%s) to Saved", server, chat, msg_id, media)
            except MirrorError as err:
                status = "failed" if tries + 1 >= MAX_TRIES else "todo"
                self.mark(server, chat, msg_id, status, str(err), tried=True)
                log.warning("%s/%s: message %s not copied (try %s): %s", server, chat, msg_id, tries + 1, err)
            self.db.commit()

    def copy(self, tg, e, msg_id, ts, media, text):
        rel = target_name(e["server"], e["chat"], msg_id, media)
        (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
        res = str(tg.call("download_media", {"chat_id": e["chat"], "message_id": msg_id,
                                             "file_path": str(self.root / rel)}, timeout=600))
        m = DOWNLOADED.search(res)
        path = Path(m.group(1)) if m else None
        if not path or not path.is_file() or path.stat().st_size == 0:
            raise MirrorError(f"download: {res[:200]}")
        cap = caption(e.get("label") or str(e["chat"]), media, {"text": text}, datetime.fromtimestamp(ts))
        res = str(tg.call("send_file", {"chat_id": self.saved, "file_path": str(path), "caption": cap}, timeout=600))
        if not res.startswith("File sent"):
            raise MirrorError(f"send: {res[:200]}")

    # ---------- thread ----------
    def run_forever(self, every, stop: threading.Event):
        while not stop.is_set():
            self.tick()
            stop.wait(every)


def start(cfg, data_dir, db_path):
    """Start the mirror thread when the config has entries; return (mirror, stop event) or None."""
    entries = cfg.get("mirror") or []
    if not entries:
        return None
    mirror = Mirror(entries, data_dir, db_path, events=cfg.get("mirror_events", True),
                    full_seconds=cfg.get("mirror_full_seconds", 600))
    stop = threading.Event()
    threading.Thread(target=mirror.run_forever, args=(cfg.get("mirror_seconds", 20), stop),
                     name="mirror", daemon=True).start()
    log.info("mirror: watching %s", ", ".join(f"{e['label']}@{e['server']}" for e in entries))
    return mirror, stop
