"""Which private chats look like a task, and the id parsing of contacts (pure, 0007 L3 PR F)."""

import re
from typing import Any

SERVICE_IDS = {777000, 93372553, 42777}  # Telegram notifications, BotFather, Telegram
BOT_NAME = re.compile(r"bot$", re.I)
CONTACT_LIST = re.compile(r"Contact IDs:[0-9, ]+")
TASK_WORDS = re.compile(
    r"masala|misol|yech|ishla(?:b|ng|sh|y)|topi?ng|hisobla|isbotla|soddalashtir|tenglama|tengsizlik|funksiya|hosila|integral|"
    r"limit|determinant|matritsa|vektor|test|savol|variant|javob|formula|grafik|chizma|kimyo|fizika|matematik|"
    r"geometri|algebra|mol\b|gramm?\b|massa|tezlik|kuch\b|energiya|zaryad|reaksiya|eritma|"
    r"задач|реш|найд|вычисл|уравнен|пример|ечим|масала|мисол|топинг",
    re.I,
)
MATH_TEXT = re.compile(
    r"\d\s*[-+*/^=<>≤≥√]\s*[\dxyzabn(]|[=<>≤≥]\s*\d|[√∫∑π]|\b[a-z]\s*\^|\b(sin|cos|tg|ln|log)\b",
    re.I,
)


def looks_like_a_task(text: Any, media: Any) -> Any:
    """Kept from a private chat: a picture, or text that reads like a problem.
    Everything else in such a chat (greetings, personal talk) is not stored at all
    (owner decision of 2026-11-09)."""
    if media and (media == "photo" or re.search(r"\.(jpe?g|png|webp|pdf)$", str(media), re.I)):
        return True
    text = text or ""
    return bool(TASK_WORDS.search(text) or MATH_TEXT.search(text))


def parse_ids(text: Any) -> Any:
    """'Contact IDs: 1295, 0, 46438, 0, ...' -> {1295, 46438, ...} (the zeros are padding); an empty
    set for anything else. The server reports a failure as a text too, and its code has digits."""
    if not isinstance(text, str) or not CONTACT_LIST.fullmatch(text):
        return set()
    return {int(x) for x in re.findall(r"[0-9]+", text) if int(x) > 0}
