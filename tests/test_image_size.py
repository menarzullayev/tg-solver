"""2026-11-20: an image over 8000 px a side made the API answer 400 and the task was dropped (oliy_matematika_tv 2746458)."""

import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from tgsolver.modules.solve.domain import llm_errors
from tgsolver.modules.solve.infrastructure import llm


def save(size, name):
    path = Path(tempfile.mkdtemp()) / name
    Image.new("RGB", size, "white").save(path)
    return path


class ImageBytesTest(unittest.TestCase):
    def test_a_huge_image_is_scaled_under_the_limit(self):
        data = llm.image_bytes(save((9000, 1200), "a.png"))
        with Image.open(io.BytesIO(data)) as im:
            self.assertLessEqual(max(im.size), llm_errors.MAX_SIDE)
        self.assertEqual(llm_errors.media_type(data, ".png"), "image/jpeg")

    def test_a_heavy_picture_sent_as_a_file_is_packed_under_the_limit(self):
        path = Path(tempfile.mkdtemp()) / "noise.png"
        Image.effect_noise((3500, 3000), 90).save(path)  # noise: a PNG cannot pack it
        self.assertGreater(path.stat().st_size, llm_errors.MAX_BYTES)
        data = llm.image_bytes(path)
        self.assertLessEqual(len(data), llm_errors.MAX_BYTES)
        with Image.open(io.BytesIO(data)) as im:
            self.assertEqual(im.size, (3500, 3000))
        self.assertEqual(llm_errors.media_type(data, ".png"), "image/jpeg")

    def test_a_normal_image_is_sent_untouched(self):
        path = save((1200, 900), "b.png")
        self.assertEqual(llm.image_bytes(path), path.read_bytes())

    def test_an_unreadable_file_is_passed_through(self):
        path = Path(tempfile.mkdtemp()) / "c.png"
        path.write_bytes(b"not an image")
        self.assertEqual(llm.image_bytes(path), b"not an image")


if __name__ == "__main__":
    unittest.main()
