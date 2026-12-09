"""Keep watched groups in one Telegram folder and out of the category folders that would also show them."""

from typing import Any


def place(tg: Any, chat: Any, folder_title: Any) -> Any:
    """Add `chat` to the folder titled `folder_title` and exclude it from every other folder that shows
    groups by category (e.g. "Group", "Unread"). Returns a short report; one failing folder does not stop
    the others."""
    folders = tg.call("list_folders", {}, timeout=60).get("folders", [])
    target = next((f for f in folders if f.get("title") == folder_title), None)
    if target is None:
        return f"folder: '{folder_title}' topilmadi"
    done, failed = [], []

    def run(title: Any, tool: Any, args: Any, ok: Any) -> Any:
        try:
            r = str(tg.call(tool, args, timeout=60))
        except Exception as e:
            r = str(e)
        if any(w in r for w in ok):
            done.append(title)
        else:
            failed.append(f"{title} ({r[:80]})")

    run(
        folder_title,
        "add_chat_to_folder",
        {"folder_id": target["id"], "chat_id": chat},
        ("added", "already"),
    )
    for f in folders:
        if f["id"] == target["id"]:
            continue
        full = tg.call("get_folder", {"folder_id": f["id"]}, timeout=60)
        if not (full.get("filters") or {}).get("groups"):
            continue  # folders without the groups category list chats by hand and never show it
        run(
            f"-{f['title']}",
            "exclude_chat_from_folder",
            {"folder_id": f["id"], "chat_id": chat},
            ("excluded",),
        )
    text = "Folder: " + ", ".join(done)
    return text + (f"; bajarilmadi: {'; '.join(failed)}" if failed else "")
