"""The 'recent solutions' block under every group answer (owner decision of 2026-11-09).

Each answer ends with the message ids of the group's last five solved problems, each a link to it, and
the #yechimlar hashtag. Most groups run a guard bot that deletes messages with links ("reklama
tarqatmang!"): a test on 2026-11-09 kept the links in 5 of 13 groups. Only groups listed in config
"links_ok" get links; the others get the hashtag alone, which still finds every answer in the group.
"""

import re
from typing import Any

from . import handwrite

HASHTAG = "#yechimlar"
# rich Markdown turns a line-leading "#word" into a Heading1 (2026-12-08 review); the escaped form stays a hashtag
RICH_HASHTAG = "\\" + HASHTAG
TITLE = "📚 Shu guruhda yaqinda yechilgan masalalar"
SUMMARY = "📚 Yaqinda yechilgan masalalar"  # a collapsed section title holds at most 32 characters
ANSWER_HEADS = ("javob", "жавоб", "ответ")
SUB = str.maketrans("0123456789+-=()", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎")
SUP = str.maketrans("0123456789+-=()", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾")
SYMBOLS = {
    r"\cdot": "·",
    r"\times": "×",
    r"\le": "≤",
    r"\ge": "≥",
    r"\leq": "≤",
    r"\geq": "≥",
    r"\ne": "≠",
    r"\neq": "≠",
    r"\approx": "≈",
    r"\pi": "π",
    r"\infty": "∞",
    r"\pm": "±",
    r"\Rightarrow": "⇒",
    r"\to": "→",
    r"\rightarrow": "→",
    r"\alpha": "α",
    r"\beta": "β",
    r"\varphi": "φ",
    r"\Delta": "Δ",
    r"\cup": "∪",
    r"\cap": "∩",
    r"\in": "∈",
    r"\circ": "°",
    r"\degree": "°",
    r"\,": " ",
    r"\;": " ",
    r"\ ": " ",
    r"\quad": " ",
    r"\%": "%",
    r"\theta": "θ",
    r"\mu": "μ",
    r"\lambda": "λ",
    r"\omega": "ω",
    r"\Omega": "Ω",
    r"\rho": "ρ",
    r"\sigma": "σ",
    r"\gamma": "γ",
    r"\delta": "δ",
    r"\epsilon": "ε",
    r"\varepsilon": "ε",
    r"\eta": "η",
    r"\nu": "ν",
    r"\tau": "τ",
    r"\phi": "φ",
    r"\psi": "ψ",
    r"\xi": "ξ",
    r"\Phi": "Φ",
    r"\Sigma": "Σ",
    r"\Lambda": "Λ",
    r"\partial": "∂",
    r"\nabla": "∇",
    r"\sim": "~",
    r"\perp": "⊥",
    r"\parallel": "∥",
    r"\angle": "∠",
    r"\ldots": "…",
    r"\dots": "…",
    r"\cdots": "⋯",
    r"\Leftrightarrow": "⇔",
    r"\iff": "⇔",
    r"\min": "min",
    r"\max": "max",
    r"\lim": "lim",
    r"\sin": "sin",
    r"\cos": "cos",
    r"\tan": "tg",
    r"\tg": "tg",
    r"\ctg": "ctg",
    r"\ln": "ln",
    r"\log": "log",
    r"\arcsin": "arcsin",
    r"\arccos": "arccos",
    r"\arctg": "arctg",
    r"\arctan": "arctg",
    r"\exp": "exp",
    r"\int": "∫",
    r"\sum": "∑",
    r"\prod": "∏",
    r"\oint": "∮",
    r"\emptyset": "∅",
    r"\varnothing": "∅",
    r"\subset": "⊂",
    r"\forall": "∀",
    r"\exists": "∃",
}
BLACKBOARD = {"R": "ℝ", "N": "ℕ", "Z": "ℤ", "Q": "ℚ", "C": "ℂ"}


def links_ok(cfg: Any, chat: Any) -> Any:
    return str(chat) in map(str, cfg.get("links_ok", []))


def pick(store: Any, chat: Any, n: Any = 5) -> Any:
    """(message id, title) of the last `n` distinct solved problems: corrections and re-checks of our own
    answers and drawing-only replies are left out, so one problem is listed once."""
    ours = {
        r[0]
        for r in store.db.execute("SELECT msg_id FROM sent WHERE chat=? AND kind='reply'", (chat,))
    }
    out, seen_titles = [], set()
    for fid, target, text in store.db.execute(
        "SELECT first_id, target_id, text FROM sent WHERE chat=? AND kind='reply' AND msg_id=first_id "
        "AND deleted=0 ORDER BY created DESC LIMIT 60",
        (chat,),
    ):
        row = store.db.execute(
            "SELECT reply_to FROM messages WHERE chat=? AND id=?", (chat, target)
        ).fetchone()
        if row and row[0] in ours:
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


def title_of(text: Any) -> Any:
    for line in (text or "").splitlines():
        if line.startswith("# "):
            return plain(line[2:].strip())
    return ""


def answer_line(text: Any) -> Any:
    """The first line of the answer section, as plain text."""
    lines = (text or "").splitlines()
    for i, line in enumerate(lines):
        if line.startswith("## ") and line[3:].strip().lower().startswith(ANSWER_HEADS):
            for nxt in lines[i + 1 :]:
                if nxt.strip() and not nxt.startswith(">"):
                    return plain(nxt.strip())
    return ""


def plain(tex: Any) -> Any:
    """Markdown with $...$ formulas -> readable plain text for a caption."""
    s = re.sub(r"\*\*|__|`", "", handwrite.strip_tags(tex))
    s = s.replace("$$", "").replace("$", "")
    s = re.sub(r"\\(?:mathrm|text|operatorname|mathbf|textbf)\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\[dt]?frac\{([^{}]*)\}\{([^{}]*)\}", r"\1/\2", s)
    s = re.sub(r"\\sqrt\{([^{}]*)\}", r"√\1", s)
    s = re.sub(
        r"\\mathbb\s*\{?\s*([A-Z])\s*\}?", lambda m: BLACKBOARD.get(m.group(1), m.group(1)), s
    )
    s = re.sub(r"\\left|\\right", "", s)
    # whole commands only: "\le" must not eat "\left", nor "\in" the start of "\int"
    s = re.sub(r"\\[a-zA-Z]+|\\[ ,;%]", lambda m: SYMBOLS.get(m.group(), m.group()), s)
    s = re.sub(
        r"_\{([0-9+\-=()]+)\}|_([0-9])", lambda m: (m.group(1) or m.group(2)).translate(SUB), s
    )
    s = re.sub(
        r"\^\{([0-9+\-=()]+)\}|\^([0-9])", lambda m: (m.group(1) or m.group(2)).translate(SUP), s
    )
    s = re.sub(r"\^\{?°\}?", "°", s)
    s = re.sub(
        r"_\{([^{}]*)\}|_([A-Za-z])", lambda m: m.group(1) or m.group(2), s
    )  # θ_min, μ_s: no "_"
    s = re.sub(
        r"\^\{([^{}]*)\}",
        lambda m: f"^{m.group(1)}" if len(m.group(1)) == 1 else f"^({m.group(1)})",
        s,
    )
    s = re.sub(r"\\[a-zA-Z]+", "", s).replace("{", "").replace("}", "").replace("\\", "")
    return re.sub(r"\s+", " ", s).strip()


TITLE_CHARS = 48


def short(title: Any) -> Any:
    """A title fit for a link text: square brackets would end the link early ("A=(1; 15]" in
    oliy_matematika_tv), so they become their full-width look-alikes; markup characters go."""
    t = re.sub(r"\*\*|__|`|~~|\|\|", "", title).replace("[", "［").replace("]", "］").strip()
    return t if len(t) <= TITLE_CHARS else t[: TITLE_CHARS - 1].rstrip() + "…"


def lines(cfg: Any, chat: Any, items: Any) -> Any:
    """One line per problem: its topic as a hidden link to the answer (owner decision of 2026-11-09), or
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


FULL_SUMMARY = "📄 To'liq yechim matni"


def unmark(text: Any) -> Any:
    """The ==result==, ++formula++ and !!warning!! tags are for the notebook pages; in a message they would show
    as they are."""
    return handwrite.strip_tags(text)


def short_answer(text: Any) -> Any:
    """The rich text under the notebook pages (owner decision of 2026-11-09: the pages show the solution,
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
    """Album caption for a page-only group: the answer, the block, the AI note, the reaction ask; at most 1024 characters.
    A group whose guard bot deletes links gets no block at all (owner decision of 2026-11-09)."""
    title, answer = title_of(text), answer_line(text)
    # the title bold and the answer on its own line (owner decision of 2026-11-09); captions take plain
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
