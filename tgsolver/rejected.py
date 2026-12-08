"""DECISION-020: pictures Telegram refused (IMAGE_PROCESS_FAILED) are kept with their details, to find the cause later.

Observation only: nothing is sent again and the answer takes the path it took before.
"""

import hashlib
import json
import logging
import shutil
import time
from pathlib import Path
from typing import Any

log = logging.getLogger("tgsolver")
MARK = "IMAGE_PROCESS_FAILED"
KEEP = 30  # cases; the oldest are removed


def paths_of(args: Any) -> Any:
    one = args.get("file_path")
    return [
        str(p)
        for p in [
            *(args.get("photos") or []),
            *(args.get("file_paths") or []),
            *([one] if one else []),
        ]
    ]


def describe(path: Any) -> Any:
    data = Path(path).read_bytes()
    out = {"file": Path(path).name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    try:
        from PIL import Image

        with Image.open(path) as im:
            out.update(
                format=im.format, mode=im.mode, size=list(im.size), info=sorted(map(str, im.info))
            )
    except Exception as e:
        out["unreadable"] = str(e)[:120]
    return out


def keep(data_dir: Any, chat: Any, tool: Any, original: Any, sent: Any, error: Any) -> Any:
    """Copy what was sent and the pictures it was made from; returns the folder, or None. Never raises."""
    try:
        root = Path(data_dir) / "rejected"
        folder = root / f"{time.strftime('%Y%m%d_%H%M%S')}_{time.time_ns() % 10**6:06d}"
        folder.mkdir(parents=True)
        files = []
        for path in dict.fromkeys([*paths_of(sent), *paths_of(original)]):
            if Path(path).is_file():
                shutil.copy2(path, folder / Path(path).name)
                files.append(describe(path))
        (folder / "case.json").write_text(
            json.dumps(
                {
                    "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "chat": str(chat),
                    "tool": tool,
                    "error": str(error)[:500],
                    "sent": [Path(p).name for p in paths_of(sent)],
                    "files": files,
                },
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )
        for old in sorted(p for p in root.iterdir() if p.is_dir())[:-KEEP]:
            shutil.rmtree(old, ignore_errors=True)
        log.warning("%s: Telegram refused a picture, kept in %s", chat, folder)
        return folder
    except Exception as e:
        log.warning("rejected picture not kept: %s", e)
        return None
