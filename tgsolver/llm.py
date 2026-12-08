"""Headless Claude Code calls (`claude -p`) with no tools and no MCP servers.

The model only ever returns structured JSON; it cannot read files or reach Telegram, so
text planted in a group message cannot make it act.
"""

import base64
import json
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any, cast

MEDIA_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}


def media_type(data: bytes, suffix: str) -> str:
    """By content first: a PNG sent as a document is saved under a .jpg name."""
    if data[:4] == bytes([0x89]) + b"PNG":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:2] == bytes([0xFF, 0xD8]):
        return "image/jpeg"
    return MEDIA_TYPES.get(suffix.lower(), "image/jpeg")


# What the last run() spent. `last_usage` is kept for single-threaded callers (product.py, tools/); the service runs
# jobs on several threads (DECISION-006 T6) and reads `usage_here()`, which is per thread.
last_usage = None
_tls = threading.local()
EFFORTS = ("low", "medium", "high", "xhigh", "max")  # `claude --help` of 2.1.318


def record_usage(used: Any) -> Any:
    """Remember what the call of THIS thread spent (and mirror it into the legacy global)."""
    global last_usage
    _tls.usage = used
    last_usage = used


def usage_here() -> Any:
    """What the last run() of the calling thread spent, or None (no result came back)."""
    return getattr(_tls, "usage", None)


class LLMError(RuntimeError):
    pass


# "cli" (claude -p, the default) or "api" (Messages API, DECISION-008). Set by configure() from config.json.
MODE = "cli"
FALLBACK_CLI = False


def configure(cfg: Any, data_dir: Any) -> Any:
    """config.json "llm": "cli"|"api"; "llm_fallback_cli": try claude -p when the API call fails; "api_key_file";
    "api_daily_budget_usd" (default 15). Called by Service.__init__, so tests and tools stay on the CLI by default."""
    global MODE, FALLBACK_CLI
    MODE = cfg.get("llm", "cli")
    if MODE not in ("cli", "api"):
        raise LLMError(f"config llm must be 'cli' or 'api', got {MODE!r}")
    FALLBACK_CLI = bool(cfg.get("llm_fallback_cli", False))
    if MODE == "api":
        from . import llm_api

        llm_api.configure(data_dir, cfg.get("api_key_file"), cfg.get("api_daily_budget_usd"))


def run(
    model: str,
    system: str,
    text: str,
    schema: dict[str, Any],
    images: Any = (),
    timeout: float = 600,
    effort: str | None = None,
    max_budget_usd: float | None = None,
) -> dict[str, Any]:
    """effort: low|medium|high|xhigh|max -> `--effort`; max_budget_usd -> `--max-budget-usd` (run-away guards,
    DECISION-006 T1; both flags exist in `claude` 2.1.318). A budget stop or a timeout raises LLMError whose text
    retry.classify_error reads as an infrastructure failure ("budget exceeded", "timeout after")."""
    if MODE == "api":
        from . import llm_api

        try:
            return cast(
                dict[str, Any],
                llm_api.run(model, system, text, schema, images, timeout, effort, max_budget_usd),
            )
        except LLMError:
            if not FALLBACK_CLI:
                raise
    return run_cli(model, system, text, schema, images, timeout, effort, max_budget_usd)


MAX_SIDE = 4000  # the API rejects images over 8000 px a side; 4000 keeps handwriting readable


def image_bytes(path: Any) -> Any:
    """Bytes of an image for the API: a side over MAX_SIDE is scaled down (long photos, scans); others are untouched."""
    path = Path(path)
    data = path.read_bytes()
    try:
        import io

        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            if max(im.size) <= MAX_SIDE:
                return data
            k = MAX_SIDE / max(im.size)
            im = cast(Any, im.convert("RGB")).resize(
                (max(1, round(im.width * k)), max(1, round(im.height * k))),
                Image.Resampling.LANCZOS,
            )
            out = io.BytesIO()
            im.save(out, "JPEG", quality=90)
            return out.getvalue()
    except Exception:
        return data


def run_cli(
    model: str,
    system: str,
    text: str,
    schema: dict[str, Any],
    images: Any = (),
    timeout: float = 600,
    effort: str | None = None,
    max_budget_usd: float | None = None,
) -> dict[str, Any]:
    content = []
    for path in images:
        path = Path(path)
        data = image_bytes(path)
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
    cmd = [
        shutil.which("claude") or "claude",
        "-p",
        "--model",
        model,
        "--tools",
        "",
        "--strict-mcp-config",
        "--mcp-config",
        '{"mcpServers":{}}',
        "--disable-slash-commands",
        "--no-session-persistence",
        # no settings, CLAUDE.md or memory: they cost about 5000 tokens per call, and the owner's
        # private notes must not share a context with text from a public group
        "--setting-sources",
        "",
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
        "--verbose",
        # the prompt goes in a file: as an argument, solve.md + format.md + figure.md grew past the
        # 32767-character Windows command line and every solve failed with WinError 206 (2026-11-09)
        "--system-prompt-file",
        "",
        "--json-schema",
        json.dumps(schema),
    ]
    if effort:
        if (
            effort not in EFFORTS
        ):  # the CLI would only warn and use its default: fail loudly instead
            raise LLMError(f"{model}: unknown effort {effort!r}")
        cmd += ["--effort", effort]
    if max_budget_usd:
        cmd += ["--max-budget-usd", f"{float(max_budget_usd):g}"]
    fd, prompt_file = tempfile.mkstemp(prefix="tgsolver_", suffix=".md")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(system)
        cmd[cmd.index("--system-prompt-file") + 1] = prompt_file
        p = subprocess.run(
            cmd,
            input=json.dumps({"type": "user", "message": {"role": "user", "content": content}})
            + "\n",
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        raise LLMError(f"{model}: timeout after {timeout}s") from None
    finally:
        try:
            os.remove(prompt_file)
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
    if result is None:
        raise LLMError(f"{model}: no result (rc={p.returncode}) {p.stderr[:300]}")
    usage = result.get("usage") or {}
    record_usage(
        {
            "input": usage.get("input_tokens", 0),
            "cache_create": usage.get("cache_creation_input_tokens", 0),
            "cache_read": usage.get("cache_read_input_tokens", 0),
            "output": usage.get("output_tokens", 0),
            "cost": result.get("total_cost_usd") or 0,
        }
    )
    if (
        "budget" in str(result.get("subtype") or "")
        or result.get("terminal_reason") == "budget_exhausted"
    ):
        raise LLMError(
            f"{model}: budget exceeded ({result.get('subtype')}): "
            f"{'; '.join(map(str, result.get('errors') or []))[:200]}"
        )
    if result.get("is_error") or not isinstance(result.get("structured_output"), dict):
        raise LLMError(f"{model}: {str(result.get('result'))[:300]}")
    return cast(dict[str, Any], result["structured_output"])
