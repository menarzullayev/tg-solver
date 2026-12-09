import unittest

from tgsolver.modules.telegram.infrastructure import folders

FOLDERS = {
    6: {"title": "Ilm-fan", "filters": {"groups": False}},
    220: {"title": "Group", "filters": {"groups": True}},
    133: {"title": "Unread", "filters": {"groups": True, "broadcasts": True}},
    249: {"title": "Personal", "filters": {"groups": False, "contacts": True}},
    47: {"title": "Channel", "filters": {"broadcasts": True}},
    2: {"title": "AD #2", "type": "shared"},
}


class FolderTg:
    def __init__(self, fail=()):
        self.calls, self.fail = [], set(fail)

    def call(self, tool, args, timeout=60):
        self.calls.append((tool, args))
        if tool == "list_folders":
            return {"folders": [{"id": i, "title": f["title"]} for i, f in FOLDERS.items()]}
        if tool == "get_folder":
            return {"id": args["folder_id"], **FOLDERS[args["folder_id"]]}
        if tool == "add_chat_to_folder":
            return f"Chat {args['chat_id']} added to folder {args['folder_id']}."
        if tool == "exclude_chat_from_folder":
            if args["folder_id"] in self.fail:
                raise RuntimeError("Could not find the input entity")
            return f"Chat {args['chat_id']} excluded from folder {args['folder_id']}."
        raise AssertionError(tool)

    def done(self, tool):
        return sorted(a["folder_id"] for t, a in self.calls if t == tool)


class PlaceTest(unittest.TestCase):
    def test_added_to_target_and_excluded_only_from_group_categories(self):
        tg = FolderTg()
        report = folders.place(tg, "newgrp", "Ilm-fan")
        self.assertEqual(tg.done("add_chat_to_folder"), [6])
        self.assertEqual(
            tg.done("exclude_chat_from_folder"), [133, 220]
        )  # not Personal, Channel, shared
        self.assertEqual(report, "Folder: Ilm-fan, -Group, -Unread")

    def test_missing_target_folder_changes_nothing(self):
        tg = FolderTg()
        self.assertIn("topilmadi", folders.place(tg, "newgrp", "Fizika"))
        self.assertEqual([t for t, _ in tg.calls], ["list_folders"])

    def test_one_failing_folder_is_reported_and_the_others_still_run(self):
        tg = FolderTg(fail={220})
        report = folders.place(tg, "newgrp", "Ilm-fan")
        self.assertEqual(tg.done("exclude_chat_from_folder"), [133, 220])
        self.assertIn("-Unread", report)
        self.assertIn("bajarilmadi: -Group (Could not find", report)


if __name__ == "__main__":
    unittest.main()
