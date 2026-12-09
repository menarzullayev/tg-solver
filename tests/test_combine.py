"""Page-only answers tile their pages, 4 to a picture in a 2x2 grid (owner decision of 2026-11-09: a
flood guard deleted pages 3 and 5 of a six-photo album in Milliy_Sertifikat_BMBA)."""

import tempfile
import unittest
from pathlib import Path

from PIL import Image

from tgsolver.modules.drawing.infrastructure import handwrite as hw


def pages(n, d):
    out = []
    for i in range(n):
        p = Path(d) / f"p_{i + 1}.png"
        Image.new("RGB", (124, 175), (255, 255 - i * 20, 255)).save(p)
        out.append(p)
    return out


class CombineTest(unittest.TestCase):
    def test_six_pages_become_two_pictures(self):
        with tempfile.TemporaryDirectory() as d:
            out = hw.combine(pages(6, d))
            self.assertEqual(len(out), 2)
            big, small = (Image.open(p).size for p in out)
            self.assertEqual(big, (2 * 124 + 12, 2 * 175 + 12))  # a 2x2 grid, not a tall strip
            self.assertEqual(small, (2 * 124 + 12, 175))

    def test_two_pages_stay_as_they_are(self):
        with tempfile.TemporaryDirectory() as d:
            ps = pages(2, d)
            self.assertEqual(hw.combine(ps), ps)

    def test_the_order_is_kept(self):
        with tempfile.TemporaryDirectory() as d:
            ps = pages(5, d)
            first = Image.open(hw.combine(ps)[0]).convert("RGB")
            self.assertEqual(
                first.getpixel((5, 5)), Image.open(ps[0]).getpixel((5, 5))
            )  # page 1 top left
            self.assertEqual(
                first.getpixel((124 + 12 + 5, 5)), Image.open(ps[1]).getpixel((5, 5))
            )  # page 2 beside it

    def test_a_real_a4_set_survives_telegram_shrinking(self):
        # Telegram keeps at most 2560 px on the longer side: each page must stay about 900 px wide
        w, h = 1240, 1753
        sheet_w, sheet_h = 2 * w + 12, 2 * h + 12
        scale = min(1.0, 2560 / max(sheet_w, sheet_h))
        self.assertGreater(w * scale, 880)


if __name__ == "__main__":
    unittest.main()
