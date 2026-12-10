"""Does a checked reply go to the group, or to the owner as a draft, and with which warnings.

Pure: the caller passes what it knows about the request, the chat and the settings.
"""

from typing import Any


def reply_warnings(solved: dict[str, Any], *, chem: Any, calc: Any, cosmetic: bool) -> list[str]:
    """What the reply warns about. Owner decision of 2026-11-09 (DECISION-004): the chemistry and
    arithmetic gates stopped only right answers in the measured drafts, so such an answer goes to
    the group with a warning. DECISION-011: so does one whose statement differs from the photo in a
    way that changes no result (`cosmetic`)."""
    warnings = []
    if chem:
        warnings.append("chem")
    if calc:
        warnings.append("calc")
    if solved.get("reading_changed") or cosmetic:
        warnings.append("reading")
    return warnings


def blocking_reason(
    solved: dict[str, Any],
    verdict: dict[str, Any],
    *,
    has_figures: bool,
    cosmetic: bool,
    forced: bool,
    thread_answers: int,
    max_rechecks: int,
    has_earlier: bool,
    min_confidence: float,
    lang_reason: str,
    problems: list[str],
    to_saved: bool,
    live: bool,
) -> str:
    """The first gate that keeps the reply out of the group; "" when none does."""
    if solved.get("drawing_only") and not has_figures:
        # the person asked for the drawing (Milliy_Sertifikat_BMBA 1014645): without it there is no
        # answer
        return "chizma so'ralgan, lekin chizma tekshiruvdan o'tmadi"
    if not verdict.get("statement_matches", True) and not cosmetic:
        return f"shart rasmga mos emas: {verdict['issues']}"
    if solved.get("disputed") and not forced and thread_answers > max_rechecks:
        # owner decision of 2026-11-09: one answer is re-checked at most 3 times, then the owner
        # decides
        return f"takroriy e'tiroz: bu javob {thread_answers - 1} marta qayta tekshirilgan"
    if (
        has_earlier
        and not forced
        and verdict.get("contradicts_earlier")
        and not solved.get("disputed")
    ):
        # a correction is posted only when the person said the earlier answer is wrong (2026-11-08)
        return f"guruhdagi oldingi javobga zid: {verdict['issues']}"
    if verdict["verdict"] != "correct":
        return (
            f"tekshiruv: {verdict['verdict']}. {verdict['issues']} "
            f"(tekshiruvchi javobi: {verdict['independent_answer']})"
        )
    if solved["confidence"] < min_confidence:
        return f"ishonch past: {solved['confidence']} (chegara {min_confidence})"
    if lang_reason:
        return lang_reason
    if problems:
        return "format telefonga sig'maydi: " + "; ".join(problems[:3])
    if to_saved:
        return "replay rejimi (tekshiruvdan o'tdi, guruhga yuborishga tayyor)"
    if not live:
        return "qoralama rejimi (tekshiruvdan o'tdi)"
    return ""


def draft_reason(blocked: str, *, assumed: bool, warnings: list[str]) -> str:
    """The reason as the owner reads it on the draft; "" stays "" (the reply goes out)."""
    if not blocked:
        return ""
    reason = f"taxmin bilan yechildi: {blocked}" if assumed else blocked
    # stopped by another gate as well: the draft says both
    return f"{reason} (ham: {', '.join(warnings)})" if warnings else reason
