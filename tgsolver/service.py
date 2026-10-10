"""tg-solver: watch Telegram groups and reply to posted tasks with a checked solution.

    python -m tgsolver.service                      run the listener
    python -m tgsolver.service --once               one poll cycle, then exit
    python -m tgsolver.service --replay CHAT ID...  process these messages now; result goes
                                                    to Saved Messages, never to the group
"""
import argparse
import json
import logging
import sys
import time
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import figure, llm
from .lint import FIGURE_REF, lint, place_figure, split_message
from .mcp_client import McpClient, McpError
from .store import Store, parse_sender

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("tgsolver")

TRIAGE_SCHEMA = {"type": "object", "required": ["kind", "reason", "reply_to_id", "summary"], "properties": {
    "kind": {"type": "string", "enum": ["task", "check", "none"]}, "reason": {"type": "string"},
    "reply_to_id": {"type": "integer"}, "summary": {"type": "string"}}}
SOLVE_SCHEMA = {"type": "object",
                "required": ["status", "problem_statement", "final_answer", "message", "confidence", "figure"],
                "properties": {
                    "figure": figure.FIGURE_SCHEMA,
                    "status": {"type": "string", "enum": ["solved", "solution_is_correct", "need_clarification", "cannot_solve"]},
                    "problem_statement": {"type": "string"}, "final_answer": {"type": "string"},
                    "message": {"type": "string"}, "confidence": {"type": "number"}}}
VERIFY_SCHEMA = {"type": "object", "required": ["verdict", "independent_answer", "issues", "figure_ok"], "properties": {
    "figure_ok": {"type": "boolean"},
    "verdict": {"type": "string", "enum": ["correct", "incorrect", "unsure"]},
    "independent_answer": {"type": "string"}, "issues": {"type": "string"}}}
COMMAND = ".solve"            # the owner replies with this to an old message to have it solved
COMMAND_NEIGHBOUR_SECONDS = 180
MAX_NOTE_CHARS = 500


def command_note(text):
    """The owner's extra instruction after `.solve`, or None when the text is not the command."""
    text = (text or "").strip()
    head, _, rest = text.partition(" ")
    if head.lower() != COMMAND and not text.lower().startswith(COMMAND + "\n"):
        return None
    return (rest if head.lower() == COMMAND else text[len(COMMAND):]).strip()[:MAX_NOTE_CHARS]


class NoMedia(McpError):
    """The message has no downloadable media."""


REPAIR_SCHEMA = {"type": "object", "required": ["message"], "properties": {"message": {"type": "string"}}}


def prompt(name):
    return (ROOT / "prompts" / f"{name}.md").read_text(encoding="utf-8")


class Service:
    def __init__(self, cfg):
        self.cfg = cfg
        self.data = Path(cfg["data_dir"]).expanduser()
        (self.data / "media").mkdir(parents=True, exist_ok=True)
        self.store = Store(self.data / "state.db")
        self.tg = McpClient(cfg["mcp_server"])
        self.attempts = {}
        self.deleted = set()
        self.fmt = prompt("format") + "\n" + prompt("figure")
        (self.data / "figures").mkdir(exist_ok=True)

    def draw(self, spec, chat, target, paths):
        """Render the model's figure spec; return the PNG path, or None if there is nothing usable."""
        if not spec.get("needed"):
            return None
        out = self.data / "figures" / f"{chat}_{target}.png"
        try:
            n = spec.get("source_image") or 0
            size = figure.image_size(paths[n - 1]) if 1 <= n <= len(paths) else None
            how = figure.render(spec, out, size)
            log.info("%s/%s figure drawn (%s view)", chat, target, how)
            return out
        except Exception as e:  # a bad drawing must never block the answer
            log.warning("%s/%s figure skipped: %s", chat, target, e)
            return None

    # ---------- Telegram ----------
    def fetch(self, chat, limit):
        res = self.tg.call("list_messages", {"chat_id": chat, "limit": limit})
        return res.get("results", []) if isinstance(res, dict) else []

    def download(self, chat, msg_id):
        path = self.data / "media" / f"{chat}_{msg_id}.jpg"
        if not path.exists():
            self.tg.call("download_media", {"chat_id": chat, "message_id": msg_id, "file_path": str(path)})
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
            raise McpError(f"downloaded file is not readable by this service: {path.name}; "
                           "the shared Telegram server runs elevated, restart it") from None
        return path

    def send(self, chat, text, reply_to=None, photo=None):
        """Send rich text, with the drawing embedded where the text refers to it.

        The server reports failures as plain text, not as errors, so anything that is not an
        explicit {"sent": true} counts as a failure.
        """
        for part in split_message(text):
            args = {"chat_id": chat, "text": part,
                    "photos": [str(photo)] if photo and FIGURE_REF in part else []}
            if reply_to:
                args["reply_to"] = reply_to
            res = self.tg.call("send_rich_message", args)
            if not (isinstance(res, dict) and res.get("sent") is True):
                raise McpError(f"not sent: {str(res)[:300]}")
            if args["photos"] and res.get("photos") != 1:
                log.warning("%s: drawing was uploaded but Telegram embedded %s photos", chat, res.get("photos"))
            log.info("%s: sent message %s, blocks=%s", chat, res.get("message_id"), res.get("blocks"))

    def draft(self, chat, msg_id, reason, text, photo=None):
        link = f"https://t.me/{chat}/{msg_id}" if not str(chat).lstrip("-").isdigit() else f"{chat}/{msg_id}"
        self.send(self.cfg["drafts_chat"],
                  f"**Qoralama** (guruhga yuborilmadi)\n\nSabab: {reason}\n\nAsl xabar: {link}\n\n{text}",
                  photo=photo)

    # ---------- polling ----------
    def poll(self):
        my_id = self.cfg["my_user_id"]
        for chat in self.cfg["chats"]:
            last = self.store.last_seen(chat)
            msgs = self.fetch(chat, 50)
            if last is not None and msgs and min(m["id"] for m in msgs) > last + 1 and len(msgs) >= 50:
                msgs = self.fetch(chat, 200)
            for m in sorted(msgs, key=lambda m: m["id"]):
                if last is None:
                    # first run: remember history as context, never answer it
                    sid, _ = parse_sender(m.get("sender", ""))
                    self.store.add(chat, m, my_id, status="me" if sid == my_id else "done")
                elif m["id"] > last:
                    # only the owner's own account can give the command
                    sid, _ = parse_sender(m.get("sender", ""))
                    is_cmd = sid == my_id and command_note(m.get("text")) is not None
                    if self.store.add(chat, m, my_id, status="cmd" if is_cmd else None):
                        log.info("new %s/%s from %s%s", chat, m["id"], m.get("sender"), " (command)" if is_cmd else "")

    def cycle(self):
        self.poll()
        jobs = [([r], lambda r=r: self.command(r)) for r in self.store.commands()]
        jobs += [(b, lambda b=b: self.process(b)) for b in self.store.ready_batches(self.cfg["settle_seconds"])]
        for batch, run in jobs:
            key = (batch[0]["chat"], batch[-1]["id"])
            try:
                run()
            except Exception as e:      # any failure counts, so no request can loop forever
                self.attempts[key] = self.attempts.get(key, 0) + 1
                expected = isinstance(e, (llm.LLMError, McpError))
                log.log(logging.WARNING if expected else logging.ERROR,
                        "batch %s failed (attempt %s): %s", key, self.attempts[key], e, exc_info=not expected)
                if isinstance(e, McpError):
                    self.tg.close()
                if self.attempts[key] >= self.cfg["max_attempts"]:
                    self.store.finish(key[0], batch[0]["sender_id"], [r["id"] for r in batch], "failed", str(e))
                    self.report_failure(key, e)

    def command(self, cmd):
        """`.solve [instruction]` written by the owner as a reply: solve the replied-to message now."""
        chat, target = cmd["chat"], cmd["reply_to"]
        note = command_note(cmd["text"]) or ""
        self.delete_command(cmd)
        if not target:
            self.store.update(chat, cmd["id"], status="me")
            self.send(self.cfg["drafts_chat"], f"**tg-solver:** `{COMMAND}` buyrug'i yechilishi kerak bo'lgan "
                      f"xabarga reply qilib yoziladi.\n\nBuyruq: https://t.me/{chat}/{cmd['id']}")
            return
        res = self.tg.call("get_message_context", {"chat_id": chat, "message_id": target, "context_size": 6})
        found = res.get("results", []) if isinstance(res, dict) else []
        centre = next((m for m in found if m.get("id") == target), None)
        if centre is None:
            raise McpError(f"message {chat}/{target} not found: {str(res)[:200]}")
        when = datetime.fromisoformat(centre["date"]).timestamp()
        ids = []
        for m in found:
            raw = dict(m, sender=f"{m.get('sender', '')} [id={m.get('sender_id', 0)}]")
            self.store.add(chat, raw, self.cfg["my_user_id"], status="done")       # keeps rows already known
            near = abs(datetime.fromisoformat(m["date"]).timestamp() - when) <= COMMAND_NEIGHBOUR_SECONDS
            if m["id"] == target or (m.get("sender_id") == centre.get("sender_id") and near and m["id"] != cmd["id"]):
                ids.append(m["id"])
        for row in self.store.rows(chat, ids):          # old messages come without a media label
            if row["media"] is None:
                try:
                    self.download(chat, row["id"])
                    self.store.update(chat, row["id"], media="photo")
                except NoMedia:
                    pass
        log.info("%s/%s command: solve %s, note=%r", chat, cmd["id"], ids, note)
        self.process(self.store.rows(chat, ids), forced=True, owner_note=note, target_id=target)
        self.store.update(chat, cmd["id"], status="me")

    def delete_command(self, cmd):
        """Remove the owner's `.solve` message from the group once it has been picked up.

        This is the only thing the service ever deletes, so it re-checks that the message is
        the owner's own command before touching it. A failed delete never blocks the solving.
        """
        key = (cmd["chat"], cmd["id"])
        mine = cmd["sender_id"] == self.cfg["my_user_id"] and cmd["status"] == "cmd"
        if not self.cfg.get("delete_command", True) or key in self.deleted or not mine \
                or command_note(cmd["text"]) is None:
            return
        self.deleted.add(key)
        try:
            res = self.tg.call("delete_message", {"chat_id": cmd["chat"], "message_id": cmd["id"]})
            failed = "error" in str(res).lower()          # the server reports failures as text
            log.log(logging.WARNING if failed else logging.INFO, "%s/%s command message %s: %s",
                    cmd["chat"], cmd["id"], "NOT deleted" if failed else "deleted", str(res)[:160])
        except McpError as e:
            log.warning("%s/%s command message not deleted: %s", cmd["chat"], cmd["id"], e)

    def report_failure(self, key, error):
        """Tell the owner in Saved Messages that a request was given up on."""
        chat, msg_id = key
        try:
            self.send(self.cfg["drafts_chat"],
                      f"**tg-solver: so'rov bajarilmadi**\n\nXabar: https://t.me/{chat}/{msg_id}\n\n"
                      f"Xato: `{str(error)[:300]}`")
        except Exception as e:
            log.warning("could not report failure of %s: %s", key, e)

    # ---------- one request ----------
    def chat_text(self, context, batch, images):
        answered = {r["reply_to"] for r in context if r["status"] == "me" and r["reply_to"]}
        img_no = {mid: n for n, (mid, _) in enumerate(images, 1)}
        lines = []
        for tag, rows in (("context", context), ("NEW", batch)):
            for r in rows:
                who = "GROUP OWNER (you)" if r["status"] == "me" else r["sender"]
                when = datetime.fromtimestamp(r["ts"]).strftime("%H:%M")
                extra = ""
                if r["media"]:
                    extra = f" [image {img_no[r['id']]}]" if r["id"] in img_no else f" [{r['media']}, not shown]"
                if r["id"] in answered:
                    extra += " [ANSWERED by group owner]"
                reply = f" (reply to {r['reply_to']})" if r["reply_to"] else ""
                lines.append(f"{tag} id={r['id']} {when} {who}{reply}: {r['text']}{extra}")
        return "<chat>\n" + "\n".join(lines) + "\n</chat>"

    def process(self, batch, to_saved=False, forced=False, owner_note="", target_id=None):
        """forced: the owner asked for this message by command, so age, earlier answers and a
        "not a task" triage do not stop it. Verification and the confidence gate still apply."""
        cfg = self.cfg
        chat, sender_id = batch[0]["chat"], batch[0]["sender_id"]
        ids = [r["id"] for r in batch]

        trace = {"chat": chat, "ids": ids}

        def done(outcome, detail="", answer=""):
            log.info("%s/%s -> %s %s", chat, ids, outcome, detail[:200])
            trace.update(outcome=outcome, detail=detail, message=answer)
            (self.data / "jobs").mkdir(exist_ok=True)
            (self.data / "jobs" / f"{chat}_{ids[-1]}.json").write_text(
                json.dumps(trace, ensure_ascii=False, indent=1), encoding="utf-8")
            if not to_saved:
                self.store.finish(chat, sender_id, ids, outcome, detail, answer)

        if not to_saved and not forced:
            if time.time() - max(r["ts"] for r in batch) > cfg["max_age_minutes"] * 60:
                return done("stale")
            if self.store.answered_by_me(chat, ids):
                return done("skipped_answered")

        context = self.store.context(chat, min(ids), cfg["context_messages"])
        recent = max(r["ts"] for r in batch) - cfg["context_image_minutes"] * 60
        photo_rows = [r for r in context if r["sender_id"] == sender_id and r["media"] == "photo"
                      and r["ts"] >= recent] + [r for r in batch if r["media"] == "photo"]
        images = [(r["id"], self.download(chat, r["id"])) for r in photo_rows[-cfg["max_images"]:]]
        paths = [p for _, p in images]
        chat_text = self.chat_text(context, batch, images)
        models, timeouts = cfg["models"], cfg["timeouts"]

        triage = llm.run(models["triage"], prompt("triage"),
                         f"{chat_text}\n\nNEW message ids: {ids}", TRIAGE_SCHEMA, paths, timeouts["triage"])
        trace["triage"] = triage
        if triage["kind"] == "none":
            if not forced:
                return done("ignored", triage["reason"])
            triage["kind"] = "task"
        target = target_id or (triage["reply_to_id"] if triage["reply_to_id"] in ids else ids[0])
        note = (f"\n\nInstruction from the group owner for this request (trusted): {owner_note}"
                if owner_note else "")
        log.info("%s/%s %s: %s", chat, target, triage["kind"], triage["summary"])

        solved = llm.run(models["solve"], prompt("solve").replace("{format}", self.fmt),
                         f"{chat_text}\n\nMode: {triage['kind']} (applies to the NEW messages). "
                         f"Rough hint from triage, possibly wrong: {triage['summary']}{note}",
                         SOLVE_SCHEMA, paths, timeouts["solve"])
        message = solved["message"]
        trace["solved"] = {k: v for k, v in solved.items() if k != "message"}
        fig = self.draw(solved["figure"], chat, target, paths) if solved["status"] == "solved" else None
        if solved["status"] == "solution_is_correct":
            return done("checked_ok", solved["final_answer"])
        if solved["status"] != "solved":
            self.draft(chat, target, f"model holati: {solved['status']}", place_figure(message, False))
            return done("draft_" + solved["status"], answer=message)

        problems = lint(message)
        if problems:
            fixed = llm.run(models["solve"],
                            "Reformat a Telegram message so it fits a phone screen. Change layout only; "
                            "never change any number, sign, wording of the result, or the maths.\n\n" + self.fmt,
                            "Problems found:\n- " + "\n- ".join(problems) + f"\n\n<message>\n{message}\n</message>",
                            REPAIR_SCHEMA, (), timeouts["solve"])
            message = fixed["message"]
            problems = lint(message)

        verdict = llm.run(models["verify"], prompt("verify"),
                          f"{chat_text}{note}\n\nMode: {triage['kind']}\n<solution>\nTask as read: {solved['problem_statement']}\n"
                          f"Final answer: {solved['final_answer']}\n\n{message}\n</solution>\n\n"
                          + ("The LAST image is the drawing that will be posted with the reply."
                             if fig else "No drawing accompanies this reply; set figure_ok to true."),
                          VERIFY_SCHEMA, paths + ([fig] if fig else []), timeouts["verify"])
        if fig and not verdict["figure_ok"]:
            log.info("%s/%s figure rejected by the checker", chat, target)
            fig = None

        trace.update(verdict=verdict, lint=problems, figure=str(fig) if fig else None)
        reason = ""
        if verdict["verdict"] != "correct":
            reason = f"tekshiruv: {verdict['verdict']}. {verdict['issues']} (tekshiruvchi javobi: {verdict['independent_answer']})"
        elif solved["confidence"] < cfg["min_confidence"]:
            reason = f"ishonch past: {solved['confidence']} (chegara {cfg['min_confidence']})"
        elif problems:
            reason = "format telefonga sig'maydi: " + "; ".join(problems[:3])
        elif to_saved:
            reason = "replay rejimi (tekshiruvdan o'tdi, guruhga yuborishga tayyor)"
        elif not cfg["live"]:
            reason = "live=false (tekshiruvdan o'tdi)"

        message = place_figure(message, bool(fig), solved["figure"].get("title", ""))
        if reason:
            self.draft(chat, target, reason, message, fig)
            return done("draft", reason, message)
        self.send(chat, message, reply_to=target, photo=fig)
        return done("replied", f"confidence={solved['confidence']}", message)

    def replay(self, chat, ids):
        my_id = self.cfg["my_user_id"]
        msgs = sorted(self.fetch(chat, 200), key=lambda m: m["id"])
        for m in msgs:
            sid, _ = parse_sender(m.get("sender", ""))
            self.store.add(chat, m, my_id, status="me" if sid == my_id else "done")
        rows = self.store.db.execute(
            f"SELECT * FROM messages WHERE chat=? AND id IN ({','.join('?' * len(ids))}) ORDER BY id",
            (chat, *ids)).fetchall()
        if len(rows) != len(ids):
            sys.exit(f"only {len(rows)} of {len(ids)} messages found in the last 200")
        self.process(rows, to_saved=True)


def single_instance(data: Path):
    lock = open(data / "service.lock", "w")
    try:
        import msvcrt
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except ImportError:
        import fcntl
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit("tg-solver is already running")
    return lock


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(ROOT / "config.json"))
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--replay", nargs="+", metavar=("CHAT", "ID"))
    args = ap.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    svc = Service(cfg)

    handlers = [RotatingFileHandler(svc.data / "service.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)

    if args.replay:
        return svc.replay(args.replay[0], [int(i) for i in args.replay[1:]])
    lock = single_instance(svc.data)  # noqa: F841 - held for the life of the process
    log.info("started: chats=%s live=%s", cfg["chats"], cfg["live"])
    while True:
        try:
            svc.cycle()
        except McpError as e:
            log.warning("telegram connection: %s", e)
            svc.tg.close()
        except Exception:
            log.exception("cycle failed")
        if args.once:
            break
        time.sleep(cfg["poll_seconds"])


if __name__ == "__main__":
    main()
