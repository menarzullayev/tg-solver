"""Owner commands in Saved Messages and in the group (moved from service.py, 0007 L3 PR B)."""

import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from tgsolver.modules.solve.application.contracts import CHECK_IN, VERIFY_SCHEMA
from tgsolver.modules.solve.application.prompts import prompt
from tgsolver.modules.storage.domain import stats_text
from tgsolver.modules.telegram.application.ports import NoMediaError, OutboxPort
from tgsolver.modules.telegram.domain import control_policy
from tgsolver.modules.telegram.domain.disclosure import with_note
from tgsolver.modules.telegram.domain.figures import figures_of, figures_text, slideshow
from tgsolver.modules.telegram.domain.mcp_protocol import McpError
from tgsolver.shared import i18n

log = logging.getLogger("tgsolver")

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


class CommandsMixin(OutboxPort):
    """The owner's commands, mixed into Service."""

    def command(self, cmd: Any) -> Any:
        """Run one command of the owner: management ones from Saved Messages, the rest from a
        group."""
        chat = cmd["chat"]
        name, arg = control_policy.parse_command(cmd["text"])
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
                answer = self.control_port.handle_me(self, cmd, name, arg)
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
                i18n.text("service-command-needs-reply", name=name)
                + "\n\n"
                + i18n.text("service-command-link", chat=chat, id=cmd["id"]),
            )
            return
        {"solve": self.cmd_solve, "fix": self.cmd_fix, "undo": self.cmd_undo}[name](cmd, arg)
        self.store.update(chat, cmd["id"], status="me")

    def cmd_stat(self, cmd: Any, arg: Any) -> Any:
        """`.stat [N|bugun]` in Saved Messages or any watched group: the full statistics where it
        was written (owner decision of 2026-11-09), a short text and two pictures. In a group
        the command message is removed; in a page-only group the text goes as the album's
        caption."""
        mine = self.is_me(cmd["chat"])
        chat = (
            self.me if mine else cmd["chat"]
        )  # the drafts chat goes out as the config writes it (an int)
        if not mine:
            self.delete_command(cmd)
        try:
            days = stats_text.parse_period(arg)
        except ValueError:
            self.send(
                self.me,
                i18n.text("service-stat-usage"),
                reply_to=cmd["id"] if mine else None,
            )
            return
        data = self.stats_port.compute(self.store, self.cfg, list(self.rt.chats), days)
        out = self.data / "stats"
        out.mkdir(exist_ok=True)
        with self.render_lock:
            pictures = self.stats_port.render(data, out)
        text = stats_text.text(data)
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
                photos=dict(enumerate(pictures, 1)),
            )
        log.info("%s: statistics sent (%s)", chat, "all" if days is None else f"{days} days")

    def own_reply(self, cmd: Any, name: Any) -> Any:
        """The service's own answer that the command replies to, or [] after telling the owner."""
        parts = self.store.sent(cmd["chat"], cmd["reply_to"], "reply")
        if not parts:
            self.send(
                self.me,
                i18n.text("service-reply-only", name=name)
                + "\n\n"
                + i18n.text("service-message-link", chat=cmd["chat"], id=cmd["reply_to"]),
            )
        return parts

    def correction(self, previous: Any, remark: Any) -> Any:
        return (
            f"this is a correction of your earlier reply. Fix what the remark says and keep "
            f"what was right. "
            f"The owner's remark: {remark}\n<earlier_reply>\n{previous}\n</earlier_reply>"
        )

    def cmd_fix(self, cmd: Any, arg: Any) -> Any:
        """`.fix remark` as a reply to the service's answer: solve again with the remark, post a
        new answer."""
        parts = self.own_reply(cmd, "fix")
        if not parts:
            return
        if not arg:
            self.send(
                self.me,
                i18n.text("service-fix-usage"),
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
            if not re.match(r"Message (\d+ )?deleted\b", str(res)):  # a failure comes back as text
                raise McpError(
                    f"could not delete {part['chat']}/{part['msg_id']}: {str(res)[:160]}"
                )
            self.store.mark_deleted(part["chat"], part["msg_id"])
            log.info("%s/%s own reply deleted on command", part["chat"], part["msg_id"])

    def cmd_send(self, cmd: Any, arg: Any) -> Any:
        """`.send [remark]` as a reply to a draft in Saved Messages: post that answer in the
        group."""
        parts = self.store.sent(self.me, cmd["reply_to"], "draft") if cmd["reply_to"] else []
        if not parts:
            return "`.send` qoralama xabariga reply qilib yoziladi."
        d = parts[0]
        chat, target = d["origin_chat"], d["target_id"]
        ids = [int(i) for i in d["batch_ids"].split(",")]
        # a draft of an older build that is only the model's "nothing to solve" explanation, or has
        # no text at
        # all, is not an answer: it must never reach a group (owner decision of 2026-11-17)
        outcome = self.store.last_outcome(chat, d["batch_ids"])
        if not (d["text"] or "").strip() or outcome in (
            "draft_cannot_solve",
            "draft_need_clarification",
        ):
            return (
                "Bu qoralama javob emas (yechib bo'lmadi yoki aniqlashtirish matni), guruhga "
                "yuborilmaydi. Qayta yechish: asl xabarga `.solve izoh` deb reply qiling."
            )
        if arg:
            self.process(
                self.store.rows(chat, ids),
                forced=True,
                owner_note=self.correction(d["text"], arg),
                target_id=target,
            )
            return (
                "Izoh bo'yicha qayta yechildi; natija tekshiruvdan o'tsa guruhga ketdi, aks "
                "holda yangi "
                "qoralama keldi."
            )
        photos = {n: p for n, p in figures_of(d["figure"]).items() if Path(p).exists()}
        sent = self.send_answer(chat, d["text"], reply_to=target, photos=photos)
        self.store.record_sent(
            chat, sent, "reply", chat, target, ids, d["text"], figures_text(photos)
        )
        self.store.finish(chat, 0, ids, "replied", "sent from a draft on command", d["text"])
        return f"Guruhga yuborildi: https://t.me/{chat}/{target}"

    def cmd_mirror(self, arg: Any) -> Any:
        """`.mirror add @user [label]`, `.mirror del @user`, `.mirror list`: the live mirror list
        (no restart)."""
        word, _, rest = (arg or "").strip().partition(" ")
        who, _, label = rest.strip().partition(" ")
        if word.lower() == "add" and who:
            return self.mirror_port.add_user(self.data, who, label)
        if word.lower() in ("del", "rm") and who:
            return self.mirror_port.remove_user(self.data, who)
        if word.lower() in ("list", ""):
            return (
                "**Media nusxalanadigan odamlar:**"
                + "\n\n"
                + self.mirror_port.describe(self.data, self.cfg.get("mirror") or [])
            )
        return "Yozilishi: `.mirror add @user [nom]`, `.mirror del @user`, `.mirror list`"

    def cmd_solve_link(self, arg: Any) -> Any:
        """`.solve https://t.me/group/123 [instruction]` written in Saved Messages: the same as
        `.solve` as a reply in the group, without writing anything there (owner request of
        2026-11-20). Only a watched group."""
        link = self.control_port.parse_message_link(arg)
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
            f"Yechish bajarildi: https://t.me/{chat}/{target}. Natija tekshiruvdan o'tsa "
            f"guruhga ketdi, "
            f"aks holda qoralama sifatida shu yerga keladi."
        )

    def cmd_solve(self, cmd: Any, note: Any) -> Any:
        """`.solve [instruction]` written by the owner as a reply: solve the replied-to message
        now."""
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
                except NoMediaError:
                    pass
        log.info("%s/%s command: solve %s, note=%r", chat, cmd["id"], ids, note)
        self.process(self.store.rows(chat, ids), forced=True, owner_note=note, target_id=target)

    def delete_command(self, cmd: Any) -> Any:
        """Remove the owner's `.solve` message from the group once it has been picked up.  This
        is the only thing the service ever deletes, so it re-checks that the message is the
        owner's own command before touching it. A failed delete never blocks the solving."""
        key = (cmd["chat"], cmd["id"])
        mine = cmd["sender_id"] in self.owners and cmd["status"] == "cmd"
        parsed = control_policy.parse_command(cmd["text"])
        if (
            not self.cfg.get("delete_command", True)
            or key in self.deleted
            or not mine
            or self.is_me(cmd["chat"])
            or parsed is None
            or parsed[0] not in control_policy.GROUP_COMMANDS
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
        """The person asked whether their solution is right and it is (decision of 2026-11-08): a
        short confirmation goes out as plain text, but only after the checker agrees the
        solution is correct."""
        cfg = self.cfg
        verdict = ask(
            "verify",
            cfg["models"]["verify"],
            prompt("verify") + CHECK_IN.get(language, ""),
            f"{chat_text}\n\nMode: confirm\n<solution>\nTask as read: "
            f"{solved['problem_statement']}\n"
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
