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

from . import folders

GROUP_COMMANDS = {"solve", "fix", "undo"}
ME_COMMANDS = {"pause", "resume", "status", "live", "add", "list", "del", "conf", "stats", "help",
               "block", "unblock", "send"}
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
`.stats [kun]` — statistika
`.block @user` / `.unblock @user` — odamga javob bermaslik
`.send [izoh]` — qoralamaga reply: uni guruhga yuborish

Guruhda, xabarga reply qilib yoziladi:

`.solve [ko'rsatma]` — shu masalani yechish
`.fix izoh` — tizim javobini tuzatib, yangisini yuborish
`.undo` — tizim javobini o'chirish"""


def parse_command(text):
    """('name', 'argument') for a known command, else None. `.Solve x` and `.solve\\nx` both count."""
    m = _COMMAND.match((text or "").strip())
    if not m:
        return None
    name = m.group(1).lower()
    if name not in GROUP_COMMANDS | ME_COMMANDS:
        return None
    return name, (m.group(2) or "").strip()[:MAX_ARG_CHARS]


def chat_name(raw):
    """'@Group', 't.me/Group', 'https://t.me/Group/12' -> 'Group'; None for anything else."""
    name = re.sub(r"^(https?://)?t\.me/", "", (raw or "").strip(), flags=re.I).lstrip("@").split("/")[0]
    return name if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{3,31}", name) else None


class Runtime:
    """Settings the owner changes from Telegram. Seeded from config.json once, then kept in a file."""

    def __init__(self, path: Path, cfg: dict):
        self.path = path
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
        else:
            data = {"paused": False, "live": bool(cfg.get("live", True)),
                    "min_confidence": cfg.get("min_confidence", 0.5),
                    "chats": {c: {"live": True} for c in cfg.get("chats", [])}, "blocked": {}}
        self.paused, self.live = data["paused"], data["live"]
        self.min_confidence, self.chats, self.blocked = data["min_confidence"], data["chats"], data["blocked"]

    def save(self):
        self.path.write_text(json.dumps(
            {"paused": self.paused, "live": self.live, "min_confidence": self.min_confidence,
             "chats": self.chats, "blocked": self.blocked}, ensure_ascii=False, indent=1), encoding="utf-8")

    def is_live(self, chat):
        return self.live and self.chats.get(chat, {}).get("live", True)

    def find_chat(self, raw):
        """A watched chat by the name the owner typed: '@Name', a t.me link, or the bare name."""
        name = (chat_name(raw) or (raw or "").strip().lstrip("@")).lower()
        return next((c for c in self.chats if c.lower() == name), None)


def _since(days):
    start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    return start - (days - 1) * 86400


def summary(svc, days=1, chat=None):
    """Counts of what happened to requests in the last `days` days (today = 1)."""
    rows = svc.store.jobs_since(_since(days))
    rows = [r for r in rows if chat is None or r["chat"] == chat]
    out = {"replied": 0, "draft": 0, "ignored": 0, "failed": 0, "other": 0}
    for r in rows:
        o = r["outcome"]
        key = "draft" if o.startswith("draft") else o if o in out else "other"
        out[key] += 1
    out["total"] = len(rows)
    return out, rows


def _mode(svc, chat):
    return "jonli" if svc.rt.is_live(chat) else "qoralama"


def handle_me(svc, cmd, name, arg):
    """Run one management command and return the text of the answer (None: say nothing)."""
    rt = svc.rt
    if name == "help":
        return HELP
    if name == "pause":
        rt.paused = True
        rt.save()
        return "To'xtatildi. Yangi xabarlar eslab qolinadi, lekin yechilmaydi. Davom ettirish: `.resume`"
    if name == "resume":
        rt.paused = False
        rt.save()
        return f"Davom etdi. Navbatda {svc.store.pending_count()} ta xabar."
    if name == "conf":
        if arg:
            try:
                value = float(arg.replace(",", "."))
            except ValueError:
                value = -1
            if not 0 <= value <= 1:
                return "Chegara 0 dan 1 gacha son bo'lishi kerak, masalan `.conf 0.7`"
            rt.min_confidence = value
            rt.save()
        return f"Ishonch chegarasi: {rt.min_confidence}"
    if name == "live":
        parts = arg.split()
        if not parts or parts[0].lower() not in ("on", "off"):
            return "Yozilishi: `.live on` yoki `.live off`, guruh uchun `.live off guruh`"
        on = parts[0].lower() == "on"
        if len(parts) > 1:
            chat = rt.find_chat(parts[1])
            if not chat:
                return f"Bunday guruh kuzatuvda yo'q: {parts[1]}"
            rt.chats[chat]["live"] = on
            rt.save()
            return f"{chat}: {_mode(svc, chat)}" + ("" if rt.live or not on else " (umumiy rejim o'chiq: `.live on`)")
        rt.live = on
        rt.save()
        return "Jonli rejim: javoblar guruhga ketadi." if on else "Qoralama rejimi: javoblar faqat sizga keladi."
    if name == "list":
        if not rt.chats:
            return "Kuzatuvda guruh yo'q. Qo'shish: `.add guruh`"
        lines = []
        for chat in rt.chats:
            counts, _ = summary(svc, 1, chat)
            last = svc.store.last_activity(chat)
            when = datetime.fromtimestamp(last).strftime("%d.%m %H:%M") if last else "yo'q"
            lines.append(f"`{chat}` — {_mode(svc, chat)}, bugun {counts['replied']} javob, oxirgi xabar {when}")
        return "**Guruhlar**\n\n" + "\n\n".join(lines)
    if name == "add":
        chat = chat_name(arg)
        if not chat:
            return "Yozilishi: `.add guruh` (username yoki t.me havolasi; taklif havolasi ishlamaydi)"
        if rt.find_chat(chat):
            return f"{rt.find_chat(chat)} allaqachon kuzatuvda."
        if not svc.fetch(chat, 1):
            return f"{chat} topilmadi yoki o'qib bo'lmadi."
        rt.chats[chat] = {"live": True, "added": time.time()}   # older messages are context, not requests
        rt.save()
        text =f"{chat} qo'shildi ({_mode(svc, chat)}). Javob faqat shu paytdan keyingi xabarlarga beriladi."
        if svc.cfg.get("watch_folder"):
            try:
                text += "\n\n" + folders.place(svc.tg, chat, svc.cfg["watch_folder"])
            except Exception as e:          # the group is watched either way; only the folder step failed
                text += f"\n\nFolder: bajarilmadi ({str(e)[:80]})"
        return text
    if name == "del":
        chat = rt.find_chat(arg)
        if not chat:
            return f"Bunday guruh kuzatuvda yo'q: {arg or '?'}"
        del rt.chats[chat]
        rt.save()
        return f"{chat} kuzatuvdan olindi. Tarix saqlanadi."
    if name in ("block", "unblock"):
        if not arg:
            names = ", ".join(rt.blocked.values()) or "bo'sh"
            return f"Bloklanganlar: {names}"
        who = svc.store.find_sender(arg.lstrip("@"))
        if who is None:
            return f"{arg} topilmadi: u kuzatilayotgan guruhlarda hali yozmagan. ID raqamini ham yozish mumkin."
        sid, label = who
        if name == "block":
            if sid in svc.owners:
                return "O'zingizni bloklab bo'lmaydi."
            rt.blocked[str(sid)] = label
        else:
            rt.blocked.pop(str(sid), None)
        rt.save()
        return f"{label}: " + ("endi avtomatik javob berilmaydi." if name == "block" else "blokdan chiqarildi.")
    if name == "status":
        counts, _ = summary(svc, 1)
        last = svc.store.last_job()
        when = datetime.fromtimestamp(last).strftime("%d.%m %H:%M") if last else "yo'q"
        groups = ", ".join(f"{c} ({_mode(svc, c)})" for c in rt.chats) or "yo'q"
        return ("**tg-solver holati**\n\n"
                f"Holat: {'pauzada' if rt.paused else 'ishlayapti'}\n\n"
                f"Rejim: {'jonli' if rt.live else 'qoralama'}\n\n"
                f"Guruhlar: {groups}\n\n"
                f"Bugun: {counts['replied']} javob, {counts['draft']} qoralama, {counts['ignored']} e'tiborsiz, "
                f"{counts['failed']} xato\n\n"
                f"Oxirgi so'rov: {when}\n\n"
                f"Ishonch chegarasi: {rt.min_confidence}\n\n"
                f"Navbatda: {svc.store.pending_count()} ta xabar")
    if name == "stats":
        try:
            days = int(arg) if arg else 1
        except ValueError:
            days = 0
        if not 1 <= days <= 365:
            return "Yozilishi: `.stats` yoki `.stats 7` (1 dan 365 gacha kun)"
        counts, rows = summary(svc, days)
        reasons, askers, waits = {}, {}, []
        for r in rows:
            if r["outcome"].startswith("draft"):
                key = (r["detail"] or r["outcome"]).split(":")[0].split("(")[0].strip()[:40] or "boshqa"
                reasons[key] = reasons.get(key, 0) + 1
            if r["outcome"] in ("replied", "draft"):
                askers[r["sender_id"]] = askers.get(r["sender_id"], 0) + 1
            asked = svc.store.message_time(r["chat"], r["msg_ids"])
            if r["outcome"] == "replied" and asked:
                waits.append(r["created"] - asked)
        text = (f"**Statistika: {'bugun' if days == 1 else f'oxirgi {days} kun'}**\n\n"
                f"So'rovlar: {counts['total']}\n\nGuruhga javob: {counts['replied']}\n\n"
                f"Qoralama: {counts['draft']}\n\nE'tiborsiz: {counts['ignored']}\n\nXato: {counts['failed']}")
        if waits:
            fast = [w for w in waits if w < 3600]           # .solve on an old message is not a wait
            if fast:
                text += f"\n\nO'rtacha javob vaqti: {round(sum(fast) / len(fast))} soniya"
        if reasons:
            text += "\n\nQoralama sabablari: " + "; ".join(f"{k} — {v}" for k, v in sorted(reasons.items(), key=lambda x: -x[1]))
        if askers:
            top = sorted(askers.items(), key=lambda x: -x[1])[:5]
            text += "\n\nEng faol so'rovchilar: " + "; ".join(
                f"{svc.store.sender_name(sid) or sid} — {n}" for sid, n in top)
        return text
    return None
