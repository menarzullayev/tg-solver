"""Live mirror list from the terminal: the running service picks a change up within one tick (about 20 s), no restart.

python tools/mirror.py add @username [label]
python tools/mirror.py add 123456789 [label]
python tools/mirror.py del @username
python tools/mirror.py list
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tgsolver.modules.storage.infrastructure import mirror  # noqa: E402

CONFIG = Path(__file__).resolve().parent.parent / "config.json"


def main(argv):
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    data = cfg.get("data_dir", "~/.tg-solver")
    cmd = argv[0] if argv else "list"
    if cmd == "add" and len(argv) >= 2:
        print(mirror.add_user(data, argv[1], " ".join(argv[2:])))
    elif cmd in ("del", "rm", "remove") and len(argv) >= 2:
        print(mirror.remove_user(data, argv[1]))
    elif cmd == "list":
        print(mirror.describe(data, cfg.get("mirror") or []))
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
