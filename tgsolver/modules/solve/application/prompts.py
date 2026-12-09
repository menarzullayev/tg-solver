"""Prompt texts from prompts/<name>.md at the repository root."""

from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]  # the repository root: prompts/ lives there


def prompt(name: Any) -> Any:
    return (ROOT / "prompts" / f"{name}.md").read_text(encoding="utf-8")
