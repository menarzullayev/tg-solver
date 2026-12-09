"""The 'recent solutions' block under every group answer (owner decision of 2026-11-09).

Each answer ends with the message ids of the group's last five solved problems, each a link to it,
and
the #yechimlar hashtag. Most groups run a guard bot that deletes messages with links ("reklama
tarqatmang!"): a test on 2026-11-09 kept the links in 5 of 13 groups. Only groups listed in config
"links_ok" get links; the others get the hashtag alone, which still finds every answer in the group.
"""

import re
from typing import Any

from tgsolver.modules.telegram.domain.recent_format import (
    ANSWER_HEADS,
    FULL_SUMMARY,
    HASHTAG,
    RICH_HASHTAG,
    SUMMARY,
    TITLE,
    links_ok,
    plain,
    short,
    title_of,
)


def pick(store: Any, chat: Any, n: Any = 5) -> Any:
    """(message id, title) of the last `n` distinct solved problems: corrections and re-checks of
    our own
    answers and drawing-only replies are left out, so one problem is listed once."""
    ours = store.reply_msg_ids(chat)
    out, seen_titles = [], set()
    for fid, target, text in store.recent_replies(chat, 60):
        if store.reply_to_of(chat, target) in ours:
            continue
        if (text or "").startswith("Chizma:"):
            continue
        title = title_of(text)
        if title and title in seen_titles:  # one problem answered twice (photo and its text)
            continue
        seen_titles.add(title)
        out.append((fid, title or str(fid)))
        if len(out) == n:
            break
    return out


def answer_line(text: Any) -> Any:
    """The first line of the answer section, as plain text."""
    lines = (text or "").splitlines()
    for i, line in enumerate(lines):
        if line.startswith("## ") and line[3:].strip().lower().startswith(ANSWER_HEADS):
            for nxt in lines[i + 1 :]:
                if nxt.strip() and not nxt.startswith(">"):
                    return plain(nxt.strip())
    return ""


def lines(cfg: Any, chat: Any, items: Any) -> Any:
    """One line per problem: its topic as a hidden link to the answer (owner decision of
    2026-11-09), or
    the bare topic where links are deleted by the group's guard bot."""
    if links_ok(cfg, chat):
        return [f"• [{short(t)}](https://t.me/{chat}/{i})" for i, t in items]
    return [f"• {short(t)}" for i, t in items]


def rich_block(cfg: Any, chat: Any, items: Any) -> Any:
    """A collapsed section for a rich answer, placed before the AI note."""
    body = "\n".join(lines(cfg, chat, items)) if items else "Shu guruhdagi barcha yechimlar:"
    return f"<details>\n<summary>{SUMMARY}</summary>\n\n{body}\n\n{RICH_HASHTAG}\n\n</details>"


def caption_block(cfg: Any, chat: Any, items: Any) -> Any:
    if items:
        return f"{TITLE}:\n" + "\n".join(lines(cfg, chat, items)) + f"\n\n{HASHTAG}"
    return f"{TITLE}: {HASHTAG}"


def short_answer(text: Any) -> Any:
    """The rich text under the notebook pages (owner decision of 2026-11-09: the pages show the
    solution,
    so the message does not repeat it in the open): the title, the answer, and the whole text in a
    collapsed section. Collapsed sections cannot nest, so the ones inside become bold lines."""
    lines = text.rstrip().split("\n")
    note = lines.pop() if lines and lines[-1].startswith("> ") else ""
    title = next((l for l in lines if l.startswith("# ")), "")
    answer, inside = [], False
    for line in lines:
        if line.startswith("## ") and line[3:].strip().lower().startswith(ANSWER_HEADS):
            inside = True
            continue
        if inside and line.startswith("#"):
            break
        if inside:
            answer.append(line)
    body = [l for l in lines if l != title]
    flat = re.sub(r"<details>\s*<summary>(.*?)</summary>", r"**\1**", "\n".join(body), flags=re.S)
    flat = flat.replace("</details>", "").strip()
    answer_md = "\n".join(answer).strip()
    if not answer_md:
        return text  # no answer section to show: keep the message whole
    head = f"{title}\n\n" if title else ""
    out = (
        f"{head}**Javob:** {answer_md}\n\n"
        f"<details>\n<summary>{FULL_SUMMARY}</summary>\n\n{flat}\n\n</details>"
    )
    return out + (f"\n\n{note}" if note else "")


def with_block(text: Any, block: Any) -> Any:
    """The rich answer with the block inserted before the closing AI note quote (or at the end)."""
    lines = text.rstrip().split("\n")
    if lines and lines[-1].startswith("> "):
        return "\n".join(lines[:-1]).rstrip() + f"\n\n{block}\n\n{lines[-1]}"
    return text.rstrip() + f"\n\n{block}"


def caption(cfg: Any, chat: Any, text: Any, items: Any, note: Any, ask: Any = "") -> Any:
    """Album caption for a page-only group: the answer, the block, the AI note, the reaction ask;
    at most 1024 characters.
    A group whose guard bot deletes links gets no block at all (owner decision of 2026-11-09)."""
    title, answer = title_of(text), answer_line(text)
    # the title bold and the answer on its own line (owner decision of 2026-11-09); captions take
    # plain
    # Markdown only, so markup characters left in the title would break the bold
    title = re.sub(r"[*_`]", "", title)
    if title and answer:
        head = f"**{title}**\nJavob: {answer}"
    else:
        head = f"**{title}**" if title else (f"Javob: {answer}" if answer else "")
    block = caption_block(cfg, chat, items) if links_ok(cfg, chat) else ""
    parts = [
        p for p in (head[:300], block, note, ask) if p
    ]  # the reaction ask closes the caption (DECISION-010)
    out = "\n\n".join(parts)
    if len(out) > 1024:
        parts[0] = parts[0][: max(0, 1024 - len(out) + len(parts[0]) - 1)]
        out = "\n\n".join(p for p in parts if p)
    return out[:1024]
