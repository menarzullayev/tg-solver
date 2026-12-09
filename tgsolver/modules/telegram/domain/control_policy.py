"""The owner's control commands: command words, help texts and parsing (0007 L3 PR F)."""

import re
from typing import Any

from tgsolver.shared.i18n import text

GROUP_COMMANDS = {"solve", "fix", "undo", "stat", "stats"}
ME_COMMANDS = {
    "pause",
    "resume",
    "status",
    "live",
    "add",
    "list",
    "del",
    "conf",
    "stat",
    "stats",
    "help",
    "block",
    "unblock",
    "send",
    "solve",
    "mirror",
}
MAX_ARG_CHARS = 500
_COMMAND = re.compile(r"\.([a-z]+)(?:\s+(.*))?\Z", re.S | re.I)
# the help text lives in locales/<lang>/control.ftl as one key per line,
# blocks separated by a blank line
HELP_BLOCKS = (
    ("help-title",),
    ("help-saved",),
    (
        "help-status",
        "help-pause",
        "help-live",
        "help-list",
        "help-add",
        "help-conf",
        "help-stat",
        "help-block",
        "help-send",
        "help-solve",
        "help-mirror",
    ),
    ("help-reply",),
    ("help-solve-reply", "help-fix", "help-undo"),
    ("help-anywhere",),
    ("help-stat-group",),
)


def help_text() -> str:
    return "\n\n".join("\n".join(text(key) for key in block) for block in HELP_BLOCKS)


def parse_command(text: Any) -> Any:
    """('name', 'argument') for a known command, else None; `.Solve x` counts."""
    m = _COMMAND.match((text or "").strip())
    if not m:
        return None
    name = m.group(1).lower()
    if name not in GROUP_COMMANDS | ME_COMMANDS:
        return None
    return name, (m.group(2) or "").strip()[:MAX_ARG_CHARS]
