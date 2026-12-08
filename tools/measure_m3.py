"""M3: offline comparison of the triage stage, Haiku (production) against Sonnet, on real messages.

Safety boundary: reads a COPY of ~/.tg-solver/state.db, never the live file, and calls `claude -p` with
tools and MCP disabled, nothing else. It never imports the Telegram client or tgsolver.service, never
sends, never writes to the live data. Output goes to ~/.tg-solver/eval-m3/ (private: holds message
text); only aggregates go into docs/measurements/M3_triage.md. tests/test_measure_m3.py enforces
the boundary by reading this file.

GOLD is one Opus label per case: an unverified model label, not a human one.

    python -m tools.measure_m3 plan
    python -m tools.measure_m3 run [--budget 15] [--limit N]
    python -m tools.measure_m3 report [--md docs/measurements/M3_triage.md]
"""

import argparse
import base64
import json
import math
import os
import random
import re
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tgsolver.plaintext import plain  # noqa: E402  (pure text helper)
from tgsolver.store import Store  # noqa: E402  (sqlite only)

DATA = Path.home() / ".tg-solver"
OUT = DATA / "eval-m3"
FROZEN = DATA / "eval-frozen-media-20261117"
FORBIDDEN = (
    "McpClient",
    "Service(",
    "tgsolver.service",
    "tgsolver.mcp_client",
    "send_answer",
    "download_media",
    "delete_message",
    "INSERT ",
    "UPDATE ",
    "DELETE ",
)

# ---- copied from tgsolver/service.py (tests/test_measure_m3.py proves they are identical) ----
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
FIRST_LOOK_SCHEMA = {
    **TRIAGE_SCHEMA,
    "properties": {
        **TRIAGE_SCHEMA["properties"],
        "kind": {"type": "string", "enum": ["task", "check", "none", "needs_image"]},
    },
}
FIRST_LOOK_NOTE = """

This is a first look: photos the same person posted earlier are not shown; they appear as
"[photo, not shown]". Choose "needs_image" when the NEW messages may refer to such a photo (for
example "shuni ishlab bering", "2-misol", "bu to'g'rimi", a correction or an added detail) or when
you cannot decide without seeing it. Otherwise classify as above."""
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")
MEDIA_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}


def is_image(media):
    media = (media or "").strip().lower()
    return media == "photo" or (media.startswith("document:") and media.endswith(IMAGE_EXTS))


# ---- measurement-only additions ----
GOLD_LABELS = ["task", "check", "needs_image", "chatter", "ad", "other"]
GOLD_SCHEMA = {
    "type": "object",
    "required": ["label", "reason", "reply_to_id", "summary"],
    "properties": {
        "label": {"type": "string", "enum": GOLD_LABELS},
        "reason": {"type": "string"},
        "reply_to_id": {"type": "integer"},
        "summary": {"type": "string"},
    },
}
GOLD_NOTE = """

For this labelling pass return "label" instead of "kind", one of:
- "task": as "task" above.
- "check": as "check" above.
- "needs_image": the NEW messages refer to a photo or figure that is not visible to you, so nothing
  can be classified from what you see.
- "chatter": greetings, thanks, opinions, memes, discussion of someone else's question, replies to
  other members.
- "ad": advertising, spam, promotions, links to channels.
- "other": anything else that is not a task or a solution to check (admin notices, votes, theory
  notes with nothing to solve, requests that cannot be answered from the visible context).
Be exact and conservative about "task"; when the message carries a concrete answerable request,
"task" is right even if it is badly worded."""
ACTIONABLE_OUTCOMES = {
    "replied",
    "draft",
    "draft_need_clarification",
    "draft_cannot_solve",
    "asked",
    "checked_ok",
    "skipped_answered",
}
STRATA = [  # (name, outcomes, quota)
    ("ignored", ("ignored",), 100),
    ("replied", ("replied",), 80),
    ("draft", ("draft", "draft_need_clarification", "draft_cannot_solve"), 40),
    ("asked", ("asked",), 25),
    ("checked_ok", ("checked_ok",), 25),
    ("skipped_answered", ("skipped_answered",), 30),
]
MODELS = {
    "gold": ("opus", "medium", 0.15),
    "haiku": ("haiku", "low", 0.05),
    "sonnet": ("sonnet", "low", 0.05),
}
SEED = 20261117


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


# ---------------------------------------------------------------------------------------------
# input reconstruction (service.process lines 825-884, group chats only)
def chat_text(store, owners, context, batch, images):
    questions = store.question_ids(context[0]["chat"]) if context else set()
    answered = {
        r["reply_to"]
        for r in context
        if r["status"] == "me" and r["reply_to"] and r["id"] not in questions
    }
    waiting = {r["reply_to"] for r in context if r["id"] in questions}
    img_no = {mid: n for n, (mid, _) in enumerate(images, 1)}
    lines = []
    for tag, rows in (("context", context), ("NEW", batch)):
        for r in rows:
            who = (
                "GROUP OWNER (you)"
                if r["status"] == "me"
                else "GROUP OWNER (second account)"
                if r["sender_id"] in owners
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


def media_path(chat, msg_id):
    for folder in (DATA / "media", FROZEN):
        found = sorted(folder.glob(f"{chat}_{msg_id}.*")) if folder.exists() else []
        found = [p for p in found if p.suffix.lower() in MEDIA_TYPES]
        if found:
            return found[0]
    return None


def build_case(store, conf, owners, job):
    """(case, None) rebuilt as service.process would send it to triage, or (None, reason)."""
    chat = job["chat"]
    if chat.isdigit():
        return None, "private chat"
    ids = [int(i) for i in job["msg_ids"].split(",") if i.strip().isdigit()]
    batch = store.rows(chat, ids)
    if not batch or len(batch) != len(ids):
        return None, "batch rows missing"
    if store.question_request(chat, [r["reply_to"] for r in batch]):
        return None, "answers our question"
    context = store.context(chat, min(ids), conf["context_messages"])
    sender_id = batch[0]["sender_id"]
    recent = max(r["ts"] for r in batch) - conf["context_image_minutes"] * 60
    photo_rows = [
        r
        for r in context
        if r["sender_id"] == sender_id and is_image(r["media"]) and r["ts"] >= recent
    ] + [r for r in batch if is_image(r["media"])]
    have = {r["id"] for r in photo_rows}
    replied = [r["reply_to"] for r in batch if r["reply_to"]]
    thread, _ = store.thread_of(chat, replied)
    replied += thread
    for req in store.rows(chat, thread):
        replied += [
            r["id"]
            for r in store.context(chat, req["id"], 6)
            if r["sender_id"] == req["sender_id"]
            and is_image(r["media"])
            and req["ts"] - conf["context_image_minutes"] * 60 <= r["ts"] <= req["ts"]
        ]
    targets = [
        r
        for r in store.rows(chat, list(dict.fromkeys(replied)))
        if is_image(r["media"]) and r["id"] not in have
    ]
    room = max(conf["max_images"] - len(targets), 0)
    photo_rows = targets + (photo_rows[max(len(photo_rows) - room, 0) :] if room else [])
    images = []
    for r in photo_rows[-conf["max_images"] :]:
        p = media_path(chat, r["id"])
        if p is None:
            return None, "photo not cached"
        images.append((r["id"], str(p)))
    own_image = any(is_image(r["media"]) for r in batch)
    return {
        "case": job["job"],
        "chat": chat,
        "ids": ids,
        "prod": job["outcome"],
        "created": job["created"],
        "own_image": own_image,
        "n_images": len(images),
        "images": [p for _, p in images],
        "first_look": bool(images) and not own_image,
        "text_with_images": chat_text(store, owners, context, batch, images),
        "text_no_images": chat_text(store, owners, context, batch, []),
        "has_text": any((r["text"] or "").strip() for r in batch),
        "has_digit_or_q": any(re.search(r"\d|\?", r["text"] or "") for r in batch),
    }, None


def plan(out=OUT, conf=None):
    conf = conf or json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    out.mkdir(parents=True, exist_ok=True)
    copy = out / "state_copy.db"
    src = DATA / "state.db"
    s = sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True)
    d = sqlite3.connect(copy)
    s.backup(d)
    d.close()
    s.close()
    store = Store(copy)
    owners = {conf.get("my_user_id"), *conf.get("owner_ids", [])}
    rng = random.Random(SEED)
    pool, population, reasons = {}, Counter(), Counter()
    for name, outcomes, _ in STRATA:
        q = ",".join("?" * len(outcomes))
        jobs = store.db.execute(
            f"SELECT * FROM jobs WHERE outcome IN ({q}) ORDER BY job", outcomes
        ).fetchall()
        rng.shuffle(jobs)
        built = []
        for j in jobs:
            c, why = build_case(store, conf, owners, j)
            if c is None:
                reasons[(name, why)] += 1
                continue
            c["stratum"] = name
            built.append(c)
        population[name] = len(built)
        pool[name] = built
    chosen, spare = [], []
    for name, _, quota in STRATA:
        photo = [c for c in pool[name] if c["n_images"]]
        text = [c for c in pool[name] if not c["n_images"]]
        take_p = photo[: int(quota * 0.5)]
        take_t = text[: quota - len(take_p)]
        if (
            len(take_p) + len(take_t) < quota
        ):  # fill the shortfall with whatever is left of the stratum
            rest = [c for c in photo[len(take_p) :] + text[len(take_t) :]]
            take_t += rest[: quota - len(take_p) - len(take_t)]
        sel = take_p + take_t
        chosen += sel
        used = {c["case"] for c in sel}
        spare += [c for c in pool[name] if c["case"] not in used]
    target = sum(q for _, _, q in STRATA)
    if len(chosen) < target:  # a thin stratum is refilled from "replied", then the rest
        for c in sorted(spare, key=lambda c: (c["stratum"] != "replied", c["case"])):
            if len(chosen) >= target:
                break
            if c["stratum"] != "ignored":
                chosen.append(c)
    rng.shuffle(chosen)
    (out / "plan.json").write_text(json.dumps(chosen, ensure_ascii=False), encoding="utf-8")
    (out / "population.json").write_text(
        json.dumps(
            {"eligible": population, "skipped": {f"{k[0]}|{k[1]}": v for k, v in reasons.items()}}
        ),
        encoding="utf-8",
    )
    store.db.close()
    return chosen, population, reasons


# ---------------------------------------------------------------------------------------------
# the thin runner (tgsolver/llm.run + --effort + --max-budget-usd + timing)
def clean_env():
    return {
        k: v
        for k, v in os.environ.items()
        if not (k.startswith("ANTHROPIC_") or k.startswith("CLAUDE_"))
    }


def build_cmd(model, schema, effort, budget, prompt_file):
    return [
        shutil.which("claude") or "claude",
        "-p",
        "--model",
        model,
        "--effort",
        effort,
        "--max-budget-usd",
        str(budget),
        "--tools",
        "",
        "--strict-mcp-config",
        "--mcp-config",
        '{"mcpServers":{}}',
        "--disable-slash-commands",
        "--no-session-persistence",
        "--setting-sources",
        "",
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
        "--verbose",
        "--system-prompt-file",
        prompt_file,
        "--json-schema",
        json.dumps(schema),
    ]


def media_type(data, suffix):
    if data[:4] == bytes([0x89]) + b"PNG":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:2] == bytes([0xFF, 0xD8]):
        return "image/jpeg"
    return MEDIA_TYPES.get(suffix.lower(), "image/jpeg")


def run_claude(model, effort, budget, system, text, schema, images=(), timeout=240):
    """-> {"out": dict|None, "cost": float, "seconds": float, "error": str|None}"""
    content = []
    for path in images:
        path = Path(path)
        data = path.read_bytes()
        content.append(
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": media_type(data, path.suffix),
                    "data": base64.b64encode(data).decode(),
                },
            }
        )
    content.append({"type": "text", "text": text})
    fd, pf = tempfile.mkstemp(prefix="m3_", suffix=".md")
    t0 = time.time()
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(system)
        p = subprocess.run(
            build_cmd(model, schema, effort, budget, pf),
            input=json.dumps({"type": "user", "message": {"role": "user", "content": content}})
            + "\n",
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout,
            env=clean_env(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        return {
            "out": None,
            "cost": 0.0,
            "seconds": time.time() - t0,
            "error": f"timeout {timeout}s",
        }
    finally:
        try:
            os.remove(pf)
        except OSError:
            pass
    result = None
    for line in p.stdout.splitlines():
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if obj.get("type") == "result":
            result = obj
    secs = time.time() - t0
    if result is None:
        return {
            "out": None,
            "cost": 0.0,
            "seconds": secs,
            "error": f"no result rc={p.returncode} {p.stderr[:150]}",
        }
    cost = result.get("total_cost_usd") or 0.0
    so = result.get("structured_output")
    if result.get("is_error") or not isinstance(so, dict):
        return {
            "out": None,
            "cost": cost,
            "seconds": secs,
            "error": f"{result.get('subtype')}: {str(result.get('result'))[:150]}",
        }
    return {"out": so, "cost": cost, "seconds": secs, "error": None}


def triage_prompt():
    return (ROOT / "prompts" / "triage.md").read_text(encoding="utf-8")


def candidate(case, model, effort, budget, call=run_claude):
    """The production cascade for one model: first look (text only) when the author has earlier photos,
    then the full call with the photos if it asks for them."""
    calls = []
    sys_p = triage_prompt()
    final = None
    if case["first_look"]:
        r = call(
            model,
            effort,
            budget,
            sys_p + FIRST_LOOK_NOTE,
            f"{case['text_no_images']}\n\nNEW message ids: {case['ids']}",
            FIRST_LOOK_SCHEMA,
            (),
        )
        calls.append(r)
        if r["out"] is not None and r["out"]["kind"] != "needs_image":
            final = r["out"]
        elif r["out"] is None:
            return {
                "kind": None,
                "calls": calls,
                "cost": sum(c["cost"] for c in calls),
                "seconds": sum(c["seconds"] for c in calls),
                "error": r["error"],
                "escalated": False,
            }
    if final is None:
        r = call(
            model,
            effort,
            budget,
            sys_p,
            f"{case['text_with_images']}\n\nNEW message ids: {case['ids']}",
            TRIAGE_SCHEMA,
            case["images"],
        )
        calls.append(r)
        final = r["out"]
    return {
        "kind": final["kind"] if final else None,
        "reply_to_id": (final or {}).get("reply_to_id"),
        "calls": [{"cost": c["cost"], "seconds": c["seconds"], "error": c["error"]} for c in calls],
        "cost": round(sum(c["cost"] for c in calls), 5),
        "seconds": round(sum(c["seconds"] for c in calls), 2),
        "error": None if final else calls[-1]["error"],
        "escalated": len(calls) > 1,
    }


def gold_label(case, call=run_claude):
    model, effort, budget = MODELS["gold"]
    r = call(
        model,
        effort,
        budget,
        triage_prompt() + GOLD_NOTE,
        f"{case['text_with_images']}\n\nNEW message ids: {case['ids']}",
        GOLD_SCHEMA,
        case["images"],
        300,
    )
    if r["out"] is None and not (r["error"] or "").startswith("error_max_budget"):
        r2 = call(
            model,
            effort,
            budget,
            triage_prompt() + GOLD_NOTE,
            f"{case['text_with_images']}\n\nNEW message ids: {case['ids']}",
            GOLD_SCHEMA,
            case["images"],
            300,
        )
        r2["cost"] += r["cost"]
        r = r2
    return {
        "label": (r["out"] or {}).get("label"),
        "cost": round(r["cost"], 5),
        "seconds": round(r["seconds"], 2),
        "error": r["error"],
    }


def run_case(case, call=run_claude):
    rec = {
        "case": case["case"],
        "stratum": case["stratum"],
        "prod": case["prod"],
        "n_images": case["n_images"],
        "first_look": case["first_look"],
        "has_digit_or_q": case["has_digit_or_q"],
        "has_text": case["has_text"],
    }
    rec["gold"] = gold_label(case, call)
    for name in ("haiku", "sonnet"):
        model, effort, budget = MODELS[name]
        rec[name] = candidate(case, model, effort, budget, call)
    return rec


class Budget:
    def __init__(self, cap, spent=0.0):
        self.cap, self.spent, self.lock = cap, spent, threading.Lock()

    def add(self, x):
        with self.lock:
            self.spent += x

    def allows(self, reserve):
        with self.lock:
            return self.spent + reserve <= self.cap


def case_cost(rec):
    return sum(rec[k]["cost"] for k in ("gold", "haiku", "sonnet"))


def run(cases, res_f, cap, limit=0, workers=3, call=run_claude, reserve=0.6):
    """Resumable: finished case ids are read from results.jsonl. Stops cleanly when the budget cap
    would be crossed (the reserve covers the cases already in flight)."""
    done, spent = set(), 0.0
    if res_f.exists():
        for line in res_f.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            done.add(r["case"])
            spent += case_cost(r)
    budget = Budget(cap, spent)
    todo = [c for c in cases if c["case"] not in done]
    if limit:
        todo = todo[:limit]
    lock, aborted = threading.Lock(), []
    f = res_f.open("a", encoding="utf-8")

    def work(c):
        if not budget.allows(reserve):
            aborted.append(c["case"])
            return
        try:
            rec = run_case(c, call)
        except Exception as e:  # recorded, never hidden
            rec = {
                "case": c["case"],
                "stratum": c["stratum"],
                "prod": c["prod"],
                "n_images": c["n_images"],
                "first_look": c["first_look"],
                "has_digit_or_q": c["has_digit_or_q"],
                "has_text": c["has_text"],
                "gold": {
                    "label": None,
                    "cost": 0,
                    "seconds": 0,
                    "error": f"{type(e).__name__}: {e}"[:200],
                },
                "haiku": {"kind": None, "cost": 0, "seconds": 0, "error": "skipped"},
                "sonnet": {"kind": None, "cost": 0, "seconds": 0, "error": "skipped"},
            }
        budget.add(case_cost(rec))
        with lock:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            print(
                f"{c['case']:>6} {c['stratum']:<16} gold={rec['gold']['label']} haiku={rec['haiku']['kind']} "
                f"sonnet={rec['sonnet']['kind']}  spent=${budget.spent:.2f}",
                flush=True,
            )

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(work, todo))
    f.close()
    return budget.spent, aborted


# ---------------------------------------------------------------------------------------------
# analysis (aggregates only)
KINDS = ["task", "check", "none"]


def gold_kind(label):
    """Opus label -> production kind. needs_image means nothing could be judged from what was shown: it
    is not a task for the decision."""
    if label in ("task", "check"):
        return label
    return "none" if label in ("chatter", "ad", "other", "needs_image") else None


def actionable(kind):
    return kind in ("task", "check")


def usable(results):
    return [
        r
        for r in results
        if gold_kind(r["gold"]["label"]) and r["haiku"]["kind"] and r["sonnet"]["kind"]
    ]


def confusion(rows, who):
    m = {g: Counter() for g in KINDS}
    for r in rows:
        m[gold_kind(r["gold"]["label"])][r[who]["kind"]] += 1
    return m


def mcnemar_p(b, c):
    """Exact two-sided McNemar (binomial) p-value for b vs c discordant pairs."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2**n
    return min(1.0, 2 * tail)


def pct(k, n):
    return "-" if n == 0 else f"{100 * k / n:.0f}%"


def ci(k, n):
    lo, hi = wilson(k, n)
    return f"{100 * lo:.0f}-{100 * hi:.0f}%"


def summarize(results, population=None):
    rows = usable(results)
    out = {
        "n_total": len(results),
        "n_usable": len(rows),
        "failed": {
            "gold": sum(1 for r in results if not r["gold"]["label"]),
            "haiku": sum(1 for r in results if not r["haiku"]["kind"]),
            "sonnet": sum(1 for r in results if not r["sonnet"]["kind"]),
        },
    }
    gold_act = [r for r in rows if actionable(gold_kind(r["gold"]["label"]))]
    gold_non = [r for r in rows if not actionable(gold_kind(r["gold"]["label"]))]
    out["gold_counts"] = Counter(r["gold"]["label"] for r in rows)
    out["gold_actionable"], out["gold_none"] = len(gold_act), len(gold_non)
    for who in ("haiku", "sonnet"):
        missed = [r for r in gold_act if not actionable(r[who]["kind"])]
        false = [r for r in gold_non if actionable(r[who]["kind"])]
        agree = sum(1 for r in rows if r[who]["kind"] == gold_kind(r["gold"]["label"]))
        out[who] = {
            "missed": len(missed),
            "missed_ids": sorted(r["case"] for r in missed),
            "missed_task": sum(1 for r in missed if gold_kind(r["gold"]["label"]) == "task"),
            "missed_check": sum(1 for r in missed if gold_kind(r["gold"]["label"]) == "check"),
            "false": len(false),
            "false_ids": sorted(r["case"] for r in false),
            "kind_agree": agree,
            "confusion": confusion(rows, who),
            "cost_mean": statistics.mean(r[who]["cost"] for r in rows) if rows else 0,
            "cost_sum": sum(r[who]["cost"] for r in rows),
            "sec_mean": statistics.mean(r[who]["seconds"] for r in rows) if rows else 0,
            "sec_median": statistics.median(r[who]["seconds"] for r in rows) if rows else 0,
            "sec_p90": sorted(r[who]["seconds"] for r in rows)[int(0.9 * (len(rows) - 1))]
            if rows
            else 0,
            "escalated": sum(1 for r in rows if r[who].get("escalated")),
            "calls_mean": statistics.mean(len(r[who]["calls"]) for r in rows) if rows else 0,
        }
    gk = lambda r: gold_kind(r["gold"]["label"])
    b = sum(1 for r in rows if r["haiku"]["kind"] == gk(r) and r["sonnet"]["kind"] != gk(r))
    c = sum(1 for r in rows if r["haiku"]["kind"] != gk(r) and r["sonnet"]["kind"] == gk(r))
    out["mcnemar"] = {"haiku_only_right": b, "sonnet_only_right": c, "p": mcnemar_p(b, c)}
    hs = [r for r in rows if r["haiku"]["kind"] != r["sonnet"]["kind"]]
    out["haiku_sonnet_disagree"] = sorted(r["case"] for r in hs)
    out["haiku_miss_sonnet_catch"] = sorted(
        r["case"]
        for r in gold_act
        if not actionable(r["haiku"]["kind"]) and actionable(r["sonnet"]["kind"])
    )
    out["sonnet_miss_haiku_catch"] = sorted(
        r["case"]
        for r in gold_act
        if actionable(r["haiku"]["kind"]) and not actionable(r["sonnet"]["kind"])
    )
    out["gold_cost_mean"] = statistics.mean(r["gold"]["cost"] for r in rows) if rows else 0
    out["gold_cost_sum"] = sum(r["gold"]["cost"] for r in results)
    out["total_cost"] = sum(case_cost(r) for r in results)
    # production decision against gold
    prod = [r for r in rows if r["prod"] != "skipped_answered"]
    out["prod_all"] = _prod(rows)
    out["prod_triaged"] = _prod(prod)
    out["prod_by_stratum"] = {
        s: _prod([r for r in rows if r["stratum"] == s])
        for s in dict.fromkeys(r["stratum"] for r in rows)
    }
    out["policies"] = policies(rows, population)
    out["by_stratum_gold"] = {
        s: Counter(r["gold"]["label"] for r in rows if r["stratum"] == s)
        for s in dict.fromkeys(r["stratum"] for r in rows)
    }
    out["weighted"] = weighted(rows, population) if population else None
    out["segments"] = {
        seg: segment(rows, f)
        for seg, f in (
            ("text only", lambda r: r["n_images"] == 0),
            ("with photos", lambda r: r["n_images"] > 0),
        )
    }
    return out


def _prod(rows):
    gold_act = [r for r in rows if actionable(gold_kind(r["gold"]["label"]))]
    gold_non = [r for r in rows if not actionable(gold_kind(r["gold"]["label"]))]
    pa = lambda r: r["prod"] != "ignored"
    return {
        "n": len(rows),
        "agree": sum(1 for r in rows if pa(r) == actionable(gold_kind(r["gold"]["label"]))),
        "missed": sum(1 for r in gold_act if not pa(r)),
        "gold_act": len(gold_act),
        "false": sum(1 for r in gold_non if pa(r)),
        "gold_non": len(gold_non),
        "missed_ids": sorted(r["case"] for r in gold_act if not pa(r)),
        "false_ids": sorted(r["case"] for r in gold_non if pa(r)),
    }


def segment(rows, pred):
    sel = [r for r in rows if pred(r)]
    act = [r for r in sel if actionable(gold_kind(r["gold"]["label"]))]
    non = [r for r in sel if not actionable(gold_kind(r["gold"]["label"]))]
    d = {"n": len(sel), "gold_act": len(act), "gold_non": len(non)}
    for who in ("haiku", "sonnet"):
        d[who] = {
            "missed": sum(1 for r in act if not actionable(r[who]["kind"])),
            "false": sum(1 for r in non if actionable(r[who]["kind"])),
        }
    return d


def group_weights(population):
    if not population:
        return None
    ign = population.get("ignored", 0)
    act = sum(v for k, v in population.items() if k != "ignored")
    return {"ignored": ign / (ign + act), "actionable": act / (ign + act)}


def policies(rows, population=None):
    """Offline replay of 'Haiku first, Sonnet on doubt'. The signal is fixed in advance of looking at
    errors only in the sense that it uses what the service has at triage time (the verdict and the
    message), never the gold label."""
    pols = {
        "Haiku only": lambda r: False,
        "Sonnet only": lambda r: True,
        "Haiku, Sonnet when Haiku says none": lambda r: r["haiku"]["kind"] == "none",
        "Haiku, Sonnet when none and (photo, digit or '?')": lambda r: (
            r["haiku"]["kind"] == "none" and (r["n_images"] > 0 or r["has_digit_or_q"])
        ),
        "Haiku, Sonnet when none and the message has a photo or digit/'?' or no text": lambda r: (
            r["haiku"]["kind"] == "none"
            and (r["n_images"] > 0 or r["has_digit_or_q"] or not r["has_text"])
        ),
    }
    res = {}
    for name, esc in pols.items():
        missed = false = cost = n_esc = 0
        wcost = wesc = 0.0
        gw = group_weights(population)
        sizes = {"ignored": sum(1 for x in rows if x["stratum"] == "ignored")}
        sizes["actionable"] = len(rows) - sizes["ignored"]
        for r in rows:
            kind = r["sonnet"]["kind"] if name == "Sonnet only" else r["haiku"]["kind"]
            c = r["sonnet"]["cost"] if name == "Sonnet only" else r["haiku"]["cost"]
            if name not in ("Haiku only", "Sonnet only") and esc(r):
                kind, c, n_esc = r["sonnet"]["kind"], c + r["sonnet"]["cost"], n_esc + 1
            g = gold_kind(r["gold"]["label"])
            if actionable(g) and not actionable(kind):
                missed += 1
            if not actionable(g) and actionable(kind):
                false += 1
            cost += c
            if gw:
                grp = "ignored" if r["stratum"] == "ignored" else "actionable"
                wcost += gw[grp] * c / sizes[grp]
                sent = name == "Sonnet only" or (name != "Haiku only" and esc(r))
                wesc += gw[grp] * (1 if sent else 0) / sizes[grp]
        res[name] = {
            "missed": missed,
            "false": false,
            "cost_mean": cost / len(rows) if rows else 0,
            "escalated": n_esc,
            "cost_w": wcost,
            "esc_w": wesc,
        }
    return res


def weighted(rows, population):
    """Reweight the stratified sample to the real mix of eligible jobs (ESTIMATE). Missed-task rate is
    taken per 1000 triaged messages."""
    gw = group_weights(population)
    ignored_pop = population.get("ignored", 0)
    act_pop = sum(v for k, v in population.items() if k != "ignored")
    out = {"pop_ignored": ignored_pop, "pop_actionable": act_pop}
    groups = {
        "ignored": [r for r in rows if r["stratum"] == "ignored"],
        "actionable": [r for r in rows if r["stratum"] != "ignored"],
    }
    w = gw
    for who in ("haiku", "sonnet"):
        miss = false = 0.0
        for g, rs in groups.items():
            if not rs:
                continue
            miss += (
                w[g]
                * sum(
                    1
                    for r in rs
                    if actionable(gold_kind(r["gold"]["label"])) and not actionable(r[who]["kind"])
                )
                / len(rs)
            )
            false += (
                w[g]
                * sum(
                    1
                    for r in rs
                    if not actionable(gold_kind(r["gold"]["label"])) and actionable(r[who]["kind"])
                )
                / len(rs)
            )
        out[who] = {"missed_per_1000": 1000 * miss, "false_per_1000": 1000 * false}
    gold_act = sum(
        w[g] * sum(1 for r in rs if actionable(gold_kind(r["gold"]["label"]))) / len(rs)
        for g, rs in groups.items()
        if rs
    )
    out["gold_actionable_per_1000"] = 1000 * gold_act
    return out


def fmt_cm(cm):
    lines = ["| gold \\ model | task | check | none |", "|---|---|---|---|"]
    for g in KINDS:
        lines.append(f"| {g} | " + " | ".join(str(cm[g][k]) for k in KINDS) + " |")
    return "\n".join(lines)


def render_md(s, meta):
    n, ga, gn = s["n_usable"], s["gold_actionable"], s["gold_none"]
    h, so = s["haiku"], s["sonnet"]
    L = []
    w = L.append
    w("# M3: triage with Haiku (production) against Sonnet, offline\n")
    w(
        f"Date: {meta['date']}. Aggregates only: no message text, names or usernames. Case ids are `jobs.job` numbers of a private database.\n"
    )
    w("## Setup and limits (read first)\n")
    w(
        f"- Sample: {s['n_total']} cases drawn with seed {SEED} from group jobs in a COPY of `state.db` "
        f"(private chats and answers to our questions excluded). {s['n_usable']} usable (gold and both candidates returned). "
        f"Failed calls: gold {s['failed']['gold']}, haiku {s['failed']['haiku']}, sonnet {s['failed']['sonnet']}."
    )
    w(
        "- Stratified, NOT the real mix: "
        + ", ".join(f"{k} {v}" for k, v in meta["quota"].items())
        + ". "
        "Eligible group jobs in the copy: "
        + ", ".join(f"{k} {v}" for k, v in meta["eligible"].items())
        + ". "
        "Photo cases exist only where the photo is still on disk (the service keeps photos 24 h), so photo cases are recent and few."
    )
    w(
        "- Each case is rebuilt as `service.process` sends it to triage (same `prompts/triage.md`, 15-message context, "
        "30-minute photo window, `[ANSWERED]` marks, first-look cascade for text with earlier photos). "
        "The small-talk pre-filter is upstream of triage and is not part of this measurement."
    )
    w(
        "- **GOLD is one Opus label per case (`opus`, effort medium), same prompt plus a six-label instruction "
        "(task, check, needs_image, chatter, ad, other). It is an unverified model label, not a human one. "
        "Opus shares a model family with the candidates, so a shared blind spot looks like agreement (the same weakness as the "
        "sibling project's group evaluation).** Gold actionable = task or check; everything else = none."
    )
    w(
        "- Candidates ran with `--effort low --max-budget-usd 0.05` per call (production uses default effort and no budget), "
        "so these are low-effort Haiku and Sonnet. Single run per case, no repetition: run-to-run noise is not measured."
    )
    w(
        f"- Gold distribution on the usable cases: "
        + ", ".join(f"{k} {v}" for k, v in sorted(s["gold_counts"].items(), key=lambda kv: -kv[1]))
        + ".\n"
    )
    w("## Main result\n")
    w(f"Usable n = {n}; gold actionable = {ga}, gold none = {gn}.\n")
    w("| | Haiku | Sonnet |")
    w("|---|---|---|")
    w(
        f"| Missed real tasks (gold task/check, model none) | {h['missed']}/{ga} = {pct(h['missed'], ga)} (CI {ci(h['missed'], ga)}) | {so['missed']}/{ga} = {pct(so['missed'], ga)} (CI {ci(so['missed'], ga)}) |"
    )
    w(
        f"| of which gold task / gold check | {h['missed_task']} / {h['missed_check']} | {so['missed_task']} / {so['missed_check']} |"
    )
    w(
        f"| False jobs (gold none, model task/check) | {h['false']}/{gn} = {pct(h['false'], gn)} (CI {ci(h['false'], gn)}) | {so['false']}/{gn} = {pct(so['false'], gn)} (CI {ci(so['false'], gn)}) |"
    )
    w(
        f"| Kind agreement with gold (3 classes) | {h['kind_agree']}/{n} = {pct(h['kind_agree'], n)} | {so['kind_agree']}/{n} = {pct(so['kind_agree'], n)} |"
    )
    w(f"| Mean cost per case (API-equivalent USD) | {h['cost_mean']:.4f} | {so['cost_mean']:.4f} |")
    w(
        f"| Mean calls per case (first look + full) | {h['calls_mean']:.2f} | {so['calls_mean']:.2f} |"
    )
    w(
        f"| Latency mean / median / p90 (s, whole case) | {h['sec_mean']:.1f} / {h['sec_median']:.1f} / {h['sec_p90']:.1f} | {so['sec_mean']:.1f} / {so['sec_median']:.1f} / {so['sec_p90']:.1f} |"
    )
    mc = s["mcnemar"]
    w(
        f"\nPaired on 3-class agreement with gold: Haiku right and Sonnet wrong {mc['haiku_only_right']}, Sonnet right and Haiku wrong {mc['sonnet_only_right']}, exact McNemar p = {mc['p']:.2f}."
    )
    w(
        f"Haiku missed and Sonnet caught: {len(s['haiku_miss_sonnet_catch'])}. Sonnet missed and Haiku caught: {len(s['sonnet_miss_haiku_catch'])}. "
        f"Haiku and Sonnet gave different kinds on {len(s['haiku_sonnet_disagree'])} of {n} cases. Gold cost: ${s['gold_cost_sum']:.2f}.\n"
    )
    w("## Confusion matrices (rows gold, columns model)\n")
    w("Haiku\n\n" + fmt_cm(h["confusion"]) + "\n")
    w("Sonnet\n\n" + fmt_cm(so["confusion"]) + "\n")
    w("## By input type\n")
    w(
        "| segment | n | gold act | Haiku missed | Sonnet missed | gold none | Haiku false | Sonnet false |"
    )
    w("|---|---|---|---|---|---|---|---|")
    for k, v in s["segments"].items():
        w(
            f"| {k} | {v['n']} | {v['gold_act']} | {v['haiku']['missed']} | {v['sonnet']['missed']} | {v['gold_non']} | {v['haiku']['false']} | {v['sonnet']['false']} |"
        )
    w("\n## Production decision against gold\n")
    w(
        "`jobs.outcome == 'ignored'` is read as production none, every other outcome as actionable. "
        "`skipped_answered` never reached triage (the owner had already answered), so a second row leaves it out.\n"
    )
    w("| set | n | agree | prod missed (gold act) | prod false (gold none) |")
    w("|---|---|---|---|---|")
    for name, p in (("all cases", s["prod_all"]), ("without skipped_answered", s["prod_triaged"])):
        w(
            f"| {name} | {p['n']} | {p['agree']} ({pct(p['agree'], p['n'])}) | {p['missed']}/{p['gold_act']} | {p['false']}/{p['gold_non']} |"
        )
    w("\nPer production stratum:\n")
    w("| stratum | n | agree | prod missed | prod false | gold counts |")
    w("|---|---|---|---|---|---|")
    for st, p in s["prod_by_stratum"].items():
        gc = ", ".join(
            f"{k} {v}" for k, v in sorted(s["by_stratum_gold"][st].items(), key=lambda kv: -kv[1])
        )
        w(
            f"| {st} | {p['n']} | {p['agree']} | {p['missed']}/{p['gold_act']} | {p['false']}/{p['gold_non']} | {gc} |"
        )
    w("\n## 'Haiku first, Sonnet on doubt' replayed offline\n")
    w(
        "Triage has no confidence field, so 'doubt' is approximated from what the service has at triage time. "
        "These rules were written down before the numbers were read, but they are tested on the same cases that "
        "measure them (no hold-out), so treat the result as optimistic.\n"
    )
    w(
        "| policy | missed tasks | false jobs | cost per case (sample) | sent to Sonnet (sample) | cost per case (real mix, ESTIMATE) | sent to Sonnet (real mix) |"
    )
    w("|---|---|---|---|---|---|---|")
    for name, p in s["policies"].items():
        esc = (
            p["escalated"]
            if name not in ("Haiku only", "Sonnet only")
            else ("0" if name == "Haiku only" else n)
        )
        wc = f"{p['cost_w']:.4f}" if p.get("cost_w") else "-"
        we = f"{100 * p['esc_w']:.0f}%" if p.get("cost_w") else "-"
        w(
            f"| {name} | {p['missed']}/{ga} | {p['false']}/{gn} | {p['cost_mean']:.4f} | {esc} | {wc} | {we} |"
        )
    if s["weighted"]:
        wt = s["weighted"]
        w("\n## Reweighted to the real job mix (ESTIMATE)\n")
        w(
            f"All replayable group jobs, counting those whose photo is gone as if they behaved like the sampled photo cases: ignored {wt['pop_ignored']}, actionable {wt['pop_actionable']}. "
            f"Gold actionable rate under that mix: about {wt['gold_actionable_per_1000']:.0f} per 1000 triaged messages. "
            "The mix is by production outcome, whose own errors are not corrected.\n"
        )
        w("| per 1000 triaged jobs | Haiku | Sonnet |")
        w("|---|---|---|")
        w(
            f"| missed real tasks | {wt['haiku']['missed_per_1000']:.1f} | {wt['sonnet']['missed_per_1000']:.1f} |"
        )
        w(
            f"| false jobs | {wt['haiku']['false_per_1000']:.1f} | {wt['sonnet']['false_per_1000']:.1f} |"
        )
    w("\n## Disagreeing case ids (gold vs model; no text)\n")
    for who, d in (("Haiku", h), ("Sonnet", so)):
        w(f"- {who} missed real tasks: {d['missed_ids'] or 'none'}")
        w(f"- {who} false jobs: {d['false_ids'] or 'none'}")
    w(f"- Haiku vs Sonnet differ: {s['haiku_sonnet_disagree'] or 'none'}")
    w(f"- Production missed (gold act, outcome ignored): {s['prod_all']['missed_ids'] or 'none'}")
    w(f"- Production false (gold none, actionable outcome): {s['prod_all']['false_ids'] or 'none'}")
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("cmd", choices=["plan", "run", "report"])
    ap.add_argument("--budget", type=float, default=15.0)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--md", type=Path, default=ROOT / "docs" / "measurements" / "M3_triage.md")
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    plan_f, res_f = a.out / "plan.json", a.out / "results.jsonl"
    if a.cmd == "plan":
        chosen, pop, reasons = plan(a.out)
        print(f"planned {len(chosen)}: {dict(Counter(c['stratum'] for c in chosen))}")
        print(
            f"with photos: {sum(1 for c in chosen if c['n_images'])}, first-look: {sum(1 for c in chosen if c['first_look'])}"
        )
        print(f"eligible: {dict(pop)}\nskipped: {dict(reasons)}")
        return 0
    if a.cmd == "run":
        cases = json.loads(plan_f.read_text(encoding="utf-8"))
        spent, aborted = run(cases, res_f, a.budget, a.limit, a.workers)
        print(
            f"spent ${spent:.2f} of ${a.budget:.2f}; not started because of the cap: {len(aborted)}"
        )
        return 0
    results = [json.loads(l) for l in res_f.read_text(encoding="utf-8").splitlines()]
    pj = json.loads((a.out / "population.json").read_text(encoding="utf-8"))
    pop = pj["eligible"]
    full = {k: v + pj["skipped"].get(f"{k}|photo not cached", 0) for k, v in pop.items()}
    s = summarize(results, full)
    meta = {
        "date": datetime.now().strftime("%Y-%m-%d"),
        "quota": {n: q for n, _, q in STRATA},
        "eligible": pop,
    }
    md = render_md(s, meta)
    notes = a.out / "recommendation.md"
    if notes.exists():
        md += "\n" + notes.read_text(encoding="utf-8")
    a.md.parent.mkdir(parents=True, exist_ok=True)
    a.md.write_text(md, encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
