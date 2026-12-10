"""Telegram output: sends, posts, downloads and reads (moved from service.py, 0007 L3 PR B)."""

import contextlib
import glob
import logging
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, cast

from tgsolver.modules.checks.domain.lint import split_message
from tgsolver.modules.drawing.infrastructure import handwrite
from tgsolver.modules.solve.infrastructure import rejected
from tgsolver.modules.storage.infrastructure.store import parse_sender
from tgsolver.modules.telegram.application.ports import NoMediaError, OutboxPort
from tgsolver.modules.telegram.application.ports import UnrenderedPagesError as UnrenderedPagesError
from tgsolver.modules.telegram.domain import recent_format
from tgsolver.modules.telegram.domain.disclosure import NOTES, REACTION_ASK, language_of
from tgsolver.modules.telegram.domain.figures import figures_text, slideshow
from tgsolver.modules.telegram.domain.mcp_protocol import McpError
from tgsolver.modules.telegram.domain.messages import IMAGE_EXTS
from tgsolver.modules.telegram.infrastructure import recent
from tgsolver.shared import i18n

log = logging.getLogger("tgsolver")
READ_BACK_WAITS = (0, 3, 10)  # seconds before each reading of what was just posted

SLOW_MODE_MARGIN = 5  # seconds added to a group's own slow mode (DECISION-021)

MAX_RICH_PHOTOS = 10  # pictures one rich message can hold (server limit)


def jpeg_for(path: Any) -> Any:
    """A PNG page as a JPEG next to it, for Telegram. Since 2026-11-21 ~21:13 the server answers
    IMAGE_PROCESS_FAILED to these PNG pages (rich messages, albums and single photos alike)
    while the same picture as a JPEG goes through; any other path, a missing file or a failed
    conversion is returned unchanged."""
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


class OutboxMixin(OutboxPort):
    """The Telegram side of the service, mixed into Service."""

    # ---------- Telegram ----------
    def fetch(self, chat: Any, limit: Any) -> Any:
        res = self.tg.call("list_messages", {"chat_id": chat, "limit": limit})
        if isinstance(res, dict):
            return res.get("results", [])
        self.check_access(chat, res)
        return []

    def listed(self, chat: Any, limit: Any) -> Any:
        """The newest messages of a chat; a failure, which the server returns as a text, is an
        McpError."""
        res = self.tg.call("list_messages", {"chat_id": chat, "limit": limit})
        if isinstance(res, str) and res.startswith("No messages found"):
            return []
        if not isinstance(res, dict) or res.get("ok") is False:
            raise McpError(f"{chat}: messages not read: {str(res)[:200]}")
        return res.get("results", [])

    def posted_since(self, chat: Any, known: Any, limit: Any) -> Any:
        """The ids of our messages that are not in `known`. What was posted is out already, so a
        failed reading is tried again and then gives [], never an error: the job would run, and
        post, a second time."""
        mine = f"[id={self.cfg['my_user_id']}]"
        for wait in READ_BACK_WAITS:
            time.sleep(wait)
            try:
                found = self.listed(chat, limit)
            except McpError as e:
                log.warning("%s: own messages not read back: %s", chat, e)
                continue
            return sorted(
                m["id"] for m in found if m["id"] not in known and mine in m.get("sender", "")
            )
        return []

    def is_me(self, chat: Any) -> Any:
        """True for the drafts chat. The config may hold a numeric supergroup id (an int) while
        the database and the commands read from it carry chat ids as text, so `chat ==
        self.me` was always false there (2026-11-16: `.send` raised KeyError('send') in the
        owner's drafts group)."""
        return str(chat) == str(self.me)

    def check_access(self, chat: Any, error: Any) -> Any:
        """A watched group that cannot be read: if Telegram says the account was removed (or the
        group is gone), stop watching it and tell the owner (owner decision of 2026-11-09: the
        account had been removed from Kimyo_Sertifikat_Chat for a day before anyone noticed).
        Any other error, such as a network fault, leaves the group watched."""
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
                i18n.text("service-account-removed", chat=chat)
                + "\n\n"
                + i18n.text("service-account-readd", chat=chat),
            )
        except McpError as e:
            log.warning("%s: removal notice not sent: %s", chat, e)

    def download(self, chat: Any, msg_id: Any) -> Any:
        """The picture of a message. The server keeps the suffix of a picture sent as a file (.png,
        .webp ...) and answers where it saved it."""
        media, stem = self.data / "media", f"{chat}_{msg_id}"
        path = next(
            (
                p
                for p in sorted(media.glob(f"{glob.escape(stem)}.*"))
                if p.stem == stem and p.suffix.lower() in IMAGE_EXTS
            ),
            None,
        )
        if path is None:
            res = self.tg.call(
                "download_media",
                {"chat_id": chat, "message_id": msg_id, "file_path": str(media / f"{stem}.jpg")},
            )
            if str(res).startswith("No media found"):
                raise NoMediaError(f"download of {chat}/{msg_id}: no media")
            m = re.fullmatch(r"Media downloaded to (.+)\.", str(res))
            saved = Path(m[1]).resolve() if m else None
            if (
                saved is None
                or saved.parent != media.resolve()
                or saved.stem != stem
                or not saved.is_file()
            ):  # worded for retry_policy: an infrastructure error
                raise McpError(
                    f"download of {chat}/{msg_id} temporarily unavailable: {str(res)[:200]}"
                )
            if saved.suffix.lower() not in IMAGE_EXTS:
                raise NoMediaError(f"download of {chat}/{msg_id}: no picture ({saved.suffix})")
            path = media / saved.name
        try:
            with open(path, "rb") as f:
                f.read(1)
        except PermissionError:
            # Written by a Telegram server process that runs with higher privileges than this
            # service (it was started from an elevated session). Drop the file so a server
            # started normally can fetch it again.
            with contextlib.suppress(OSError):
                path.unlink()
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
        """Send rich text, with each drawing embedded where the text refers to it.  photos:
        {figure number: png}; `photo` is figure 1. In each part the figures it shows are
        renumbered p1, p2 ... in the order they appear, as the server numbers the uploads. The
        server reports failures as plain text, not as errors, so anything that is not an
        explicit {"sent": true} counts as a failure."""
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

    def send_gap(self, chat: Any) -> Any:
        """Seconds between two messages to `chat`: config "send_gap_seconds" wins over the
        group's slow mode."""
        configured = self.cfg.get("send_gap_seconds", {})
        if str(chat) in configured:
            return configured[str(chat)]
        slow = self.group_rules(chat)["slow"]
        return slow + SLOW_MODE_MARGIN if slow else 0

    def post(self, chat: Any, tool: Any, args: Any, **kw: Any) -> Any:
        """One message to a chat, no sooner than the chat's send_gap() after the last attempt: a
        failed send may still have reached Telegram, so it starts the gap too."""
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
        for _n, png in sorted((photos or {}).items()):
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
        """The pictures for the notebook pages: the pencil version of a figure where there is
        one."""
        out = {}
        for n, p in (photos or {}).items():
            hand = Path(p).with_name(Path(p).stem + "_hand.png")
            out[n] = hand if hand.exists() else p
        return out

    def handwritten_pages(self, chat: Any, text: Any, photos: Any = None, key: Any = None) -> Any:
        """The answer as handwritten notebook pages (PNG paths); [] when switched off or on any
        error."""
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
                    date=datetime.now(datetime.now().astimezone().tzinfo).strftime("%d.%m.%Y"),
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
        """A rich answer opening with its handwritten pages as a carousel (decisions of
        2026-11-04 and 2026-11-05). A rich message holds at most MAX_RICH_PHOTOS pictures,
        drawings included: pages that do not fit follow in a reply. If the message with pages
        fails, the answer is sent again without them, so it is never lost."""
        photos = dict(photos or {})
        pages = self.handwritten_pages(chat, text, photos, key or reply_to)
        # the group's last solved problems under every group answer (2026-11-09); not in drafts or
        # DMs
        group = (
            not self.is_me(chat) and chat in self.rt.chats and self.cfg.get("recent_block", True)
        )
        # the list of recent problems lives only where links survive (tests of 2026-11-09); the
        # other groups
        # get the hashtag alone under a rich answer (DECISION-021)
        with_recent = group and recent_format.links_ok(self.cfg, chat)
        ids = recent.pick(self.store, chat) if with_recent else []
        if str(chat) in map(str, self.cfg.get("pages_only", [])):
            if getattr(
                self, "last_fallbacks", None
            ):  # the pages are all the reader gets: raw LaTeX must not go out
                raise UnrenderedPagesError(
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
        text = recent_format.unmark(text)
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
                recent.with_block(text, recent_format.RICH_HASHTAG),
                recent.with_block(shown, recent_format.RICH_HASHTAG),
            )
        if (
            not self.is_me(chat)
            and self.cfg.get("reaction_ask", False)
            and NOTES[language_of(text)] in text
        ):
            # DECISION-010: a rich answer closes with the invitation too (after the AI note, so the
            # note is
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
                # a call that timed out may still have been delivered (kimyodan_masalalar_guruh
                # 2643860, 2026-11-20):
                # sending the fallback then hit the group's slowmode, failed the whole job and
                # solved the task a second time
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
        """[id] of our own message in `chat` that replies to `reply_to` and is at most `window`
        seconds old, else None: what a send that timed out left behind. Any failure to look is
        "not found"."""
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
        """For groups whose guard bot removes rich messages: the pages as albums and nothing
        else. The tools do not return album ids, so ours are read back from the chat."""
        if not pages:
            raise McpError(
                f"{chat}: no handwritten pages and rich answers are removed here, nothing sent"
            )
        if self.cfg.get("combine_pages", True) and not handwrite.SPREAD:
            # every photo of an album counts as a message for flood guards: fewer, tiled pictures
            # (an open notebook is already two pages in one picture)
            with self.render_lock:
                pages = handwrite.combine(pages)

        known = {m["id"] for m in self.listed(chat, 30)}
        for k in range(0, len(pages), 10):
            chunk = [str(p) for p in pages[k : k + 10]]
            args = {"chat_id": chat}
            if caption and k == 0:
                # the AI note under the first album, readable without opening the pages (2026-11-08)
                args["caption"] = caption
            if reply_to:
                args["topic_id"] = reply_to  # the server sends it as a reply to this message
            try:
                res = (
                    self.post(chat, "send_file", {**args, "file_path": chunk[0]}, timeout=300)
                    if len(chunk) == 1
                    else self.post(chat, "send_album", {**args, "file_paths": chunk}, timeout=300)
                )
            except McpError as e:
                if k == 0 and not self.posted_since(chat, known, 30):
                    raise
                # an error would post the pages that did arrive a second time
                log.warning("%s/%s: pages from %s on: %s", chat, reply_to, k + 1, e)
                if k:
                    break
                continue  # the call failed, but its album is in the chat
            if not str(res).startswith(
                ("File sent", "Album sent")
            ):  # failures come back as plain text
                if k == 0:
                    raise McpError(f"{chat}: pages not sent: {str(res)[:200]}")
                log.warning("%s/%s: pages from %s on: %s", chat, reply_to, k + 1, str(res)[:200])
                break
        sent = self.posted_since(chat, known, 30)
        log.info("%s/%s: sent %s pages as albums, messages %s", chat, reply_to, len(pages), sent)
        return sent

    def send_pages(self, chat: Any, pages: Any, reply_to: Any = None) -> Any:
        """Handwritten pages replying to `reply_to`: a carousel per 10 pictures, an album if that
        fails."""
        sent = 0
        for k in range(0, len(pages), 10):
            chunk = pages[k : k + 10]
            try:
                self.send(
                    chat,
                    f"{slideshow(1, len(chunk))}\n\n{i18n.text('service-continued')}",
                    reply_to=reply_to,
                    photos=dict(enumerate(chunk, 1)),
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
        """The head of a draft in Saved Messages (owner decision of 2026-11-09): where and from
        whom in one line, the reason as a quote, the original as a hidden link, and the one
        command that sends it."""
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
            f"{head}\n\n> {reason}\n\n[Asl xabar]({link}) · yuborish: shu xabarga `.send` deb "
            f"reply qiling, "
            f"izoh bilan tuzatish: `.send izoh`\n\n"
        )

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
