"""2026-11-21: Telegram answered IMAGE_PROCESS_FAILED to the PNG pages; they go out as JPEG now."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from test_control import ControlTest
from tgsolver.service import jpeg_for


def png(mode="RGBA", name="page.png"):
    path = Path(tempfile.mkdtemp()) / name
    Image.new(mode, (40, 80), (200, 180, 140, 255) if mode == "RGBA" else (200, 180, 140)).save(
        path
    )
    return path


class JpegForTest(unittest.TestCase):
    def test_a_png_page_becomes_a_jpeg_next_to_it(self):
        for mode in ("RGBA", "RGB"):
            src = png(mode)
            out = Path(jpeg_for(src))
            self.assertEqual(out, src.with_suffix(".jpg"))
            with Image.open(out) as im:
                self.assertEqual((im.format, im.mode, im.size), ("JPEG", "RGB", (40, 80)))

    def test_other_paths_and_missing_files_are_left_alone(self):
        self.assertEqual(jpeg_for("plan.dxf"), "plan.dxf")
        self.assertEqual(jpeg_for("missing.png"), "missing.png")
        bad = png()
        bad.write_bytes(b"not a png")
        self.assertEqual(jpeg_for(bad), str(bad))


class PostTest(ControlTest):
    def test_every_picture_tool_gets_jpegs(self):
        src = png()
        calls = []
        self.svc.tg.call = lambda tool, args, **kw: calls.append((tool, args)) or {"sent": True}
        self.svc.post("grp", "send_rich_message", {"photos": [str(src)], "text": "x"})
        self.svc.post("grp", "send_album", {"file_paths": [str(src), str(src)]})
        self.svc.post("grp", "send_file", {"file_path": str(src)})
        self.svc.post("grp", "send_file", {"file_path": "plan.dxf"})
        self.assertEqual(calls[0][1]["photos"], [str(src.with_suffix(".jpg"))])
        self.assertEqual(calls[1][1]["file_paths"], [str(src.with_suffix(".jpg"))] * 2)
        self.assertEqual(calls[2][1]["file_path"], str(src.with_suffix(".jpg")))
        self.assertEqual(calls[3][1]["file_path"], "plan.dxf")

    def test_it_can_be_switched_off(self):
        src = png()
        calls = []
        self.svc.cfg["jpeg_pages"] = False
        self.svc.tg.call = lambda tool, args, **kw: calls.append(args) or {}
        self.svc.post("grp", "send_file", {"file_path": str(src)})
        self.assertEqual(calls[0]["file_path"], str(src))


if __name__ == "__main__":
    unittest.main()
