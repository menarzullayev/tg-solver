"""Pure rules of recent (no database, files, network or subprocess; 0007 L3 PR H)."""

import re
from typing import Any

from tgsolver.modules.drawing.domain.plaintext import strip_tags

HASHTAG = "#yechimlar"
# rich Markdown turns a line-leading "#word" into a Heading1 (2026-12-08 review); the escaped form
# stays a hashtag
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


def title_of(text: Any) -> Any:
    for line in (text or "").splitlines():
        if line.startswith("# "):
            return plain(line[2:].strip())
    return ""


def plain(tex: Any) -> Any:
    """Markdown with $...$ formulas -> readable plain text for a caption."""
    s = re.sub(r"\*\*|__|`", "", strip_tags(tex))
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


FULL_SUMMARY = "📄 To'liq yechim matni"


def unmark(text: Any) -> Any:
    """The ==result==, ++formula++ and !!warning!! tags are for the notebook pages; in a message
    they would show
    as they are."""
    return strip_tags(text)
