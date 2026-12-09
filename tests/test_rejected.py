"""DECISION-020: a picture Telegram refuses is kept for analysis; the send itself behaves as before."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from test_clarify import GROUP, Base
from tgsolver.modules.solve.infrastructure import rejected
from tgsolver.modules.telegram.domain.mcp_protocol import McpError

REFUSED = "An error occurred (code: MEDIA-ERR-763): Telegram returned IMAGE_PROCESS_FAILED (ImageProcessFailed)."


class KeepTest(Base):
    def setUp(self):
        super().setUp()
        self.png = Path(tempfile.mkdtemp()) / "page.png"
        Image.new("RGBA", (40, 80), (200, 180, 140, 255)).save(self.png)

    def post(self, result):
        self.svc.tg.call = mock.Mock(
            side_effect=result if isinstance(result, Exception) else None, return_value=result
        )
        return self.svc.post(GROUP, "send_file", {"file_path": str(self.png)})

    def cases(self):
        root = self.svc.data / "rejected"
        return sorted(root.iterdir()) if root.is_dir() else []

    def test_an_error_text_is_kept_and_returned_unchanged(self):
        self.assertEqual(self.post(REFUSED), REFUSED)
        (folder,) = self.cases()
        self.assertEqual(
            sorted(p.name for p in folder.iterdir()), ["case.json", "page.jpg", "page.png"]
        )
        case = json.loads((folder / "case.json").read_text(encoding="utf-8"))
        self.assertEqual(
            (case["chat"], case["tool"], case["sent"]), (GROUP, "send_file", ["page.jpg"])
        )
        self.assertEqual({f["format"] for f in case["files"]}, {"JPEG", "PNG"})

    def test_an_exception_is_kept_and_raised_unchanged(self):
        err = McpError("[400 IMAGE_PROCESS_FAILED] - The server failed to process your image")
        with self.assertRaises(McpError) as got:
            self.post(err)
        self.assertIs(got.exception, err)
        self.assertEqual(len(self.cases()), 1)
        self.assertEqual(self.svc.tg.call.call_count, 1)  # observation only: no second send

    def test_other_errors_and_successes_keep_nothing(self):
        self.post("File sent to chat grp.")
        self.post("An error occurred (code: GEN-ERR-1)")
        with self.assertRaises(McpError):
            self.post(McpError("timeout waiting for tools/call"))
        self.assertEqual(self.cases(), [])

    def test_a_failure_to_keep_never_changes_the_send(self):
        with mock.patch.object(rejected.shutil, "copy2", side_effect=OSError("disk full")):
            self.assertEqual(self.post(REFUSED), REFUSED)

    def test_only_the_newest_cases_stay(self):
        with mock.patch.object(rejected, "KEEP", 2):
            made = [
                rejected.keep(self.svc.data, GROUP, "send_file", {}, {}, MARKED) for MARKED in "abc"
            ]
        self.assertTrue(all(made))
        self.assertEqual(len(self.cases()), 2)


if __name__ == "__main__":
    unittest.main()
