"Solve answers: checking and laying out what the model returned."

import json
import re
from typing import Any

from tgsolver.modules.checks.domain.lint import FIGURE_MARK_RE

QUESTION_BAD = re.compile(
    r"[$\\`*]|https?://|t\.me/|@\w", re.I
)  # goes out as plain text, with nothing a guard bot dislikes


def chain_only(spec: Any) -> Any:
    "True for a drawing that is a chain of steps (a scheme spec fills `scheme` and nothing else)."
    return (spec.get("scheme") or {}).get("kind") == "chain"


def with_situation(specs: Any, new: Any, message: Any) -> Any:
    """Put the situation drawings `new` ({before: [spec, ...]}) in front of the drawings they
    belong to: (specs, message) with every {{figure N}} mark renumbered and the new marks on
    the lines before it."""
    order, place = [], {}
    for i, s in enumerate(specs, 1):
        marks = []
        for sp in new.get(i, []):
            order.append(sp)
            marks.append(len(order))
        order.append(s)
        place[i] = [*marks, len(order)]

    def mark(m: Any) -> Any:
        i = int(m.group(1) or 1)
        return "\n\n".join(f"{{{{figure {k}}}}}" for k in place[i]) if i in place else m.group(0)

    return order, FIGURE_MARK_RE.sub(mark, message)


def clean_question(text: Any) -> Any:
    """The question the model wants to ask the person, or None when it may not go to a group as
    it is."""
    text = (text or "").strip()
    return text if 10 <= len(text) <= 300 and not QUESTION_BAD.search(text) else None


def unwrap_json_message(solved: Any) -> Any:
    """(solved, changed). A model may put its whole structured answer, `{"message": "...",
    "figures": []}`, into the `message` field (2026-11-17, Sonnet, oliy_matematika_tv 2746448:
    the draft was raw JSON, the format check and the repair both failed on it). Only a JSON
    object with a non- empty string `message` is opened; any other text, including a real
    answer that happens to start with "{", is left as it is."""
    text = solved.get("message")
    if not isinstance(text, str):
        return solved, False
    stripped = text.strip()
    if not (stripped.startswith("{") and stripped.endswith("}")):
        return solved, False
    try:
        obj = json.loads(stripped)
    except ValueError:
        return solved, False
    inner = obj.get("message") if isinstance(obj, dict) else None
    if not isinstance(inner, str) or not inner.strip():
        return solved, False
    out = dict(solved, message=inner)
    if not solved.get("figures") and isinstance(obj.get("figures"), list):
        out["figures"] = obj["figures"]
    return out, True


def cosmetic_difference(verdict: Any, cfg: Any) -> Any:
    """DECISION-011: the checker says the statement differs from the photo but the difference
    changes no result, and the solution is otherwise correct."""
    return bool(
        not verdict.get("statement_matches", True)
        and verdict.get("verdict") == "correct"
        and verdict.get("statement_difference_matters") is False
        and cfg.get("cosmetic_statement_ok", True)
    )
