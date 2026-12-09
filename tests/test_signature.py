"""Every notebook page names its source in the bottom right corner (owner decision of 2026-11-09)."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tgsolver.modules.drawing.infrastructure import handwrite as hw

ROOT = Path(__file__).resolve().parent.parent


def texts(page):
    return [t.get_text() for t in page.ax.texts]


class SignatureTest(unittest.TestCase):
    def test_each_page_carries_the_handle_below_the_writing_area(self):
        hw._setup()
        with mock.patch.object(hw, "SIGNATURE", "@menarzullayev"):
            page = hw.Page()
        sig = [t for t in page.ax.texts if t.get_text() == "@menarzullayev"]
        self.assertEqual(len(sig), 1)
        self.assertGreater(sig[0].get_position()[1], hw.BOTTOM)  # below the last line of writing
        self.assertEqual(len(page.ax.patches), 4)  # backdrop, circle, plane, fold
        hw.plt.close(page.fig)

    def test_an_empty_signature_draws_nothing(self):
        hw._setup()
        with mock.patch.object(hw, "SIGNATURE", ""):
            page = hw.Page()
        self.assertNotIn("@menarzullayev", texts(page))
        self.assertEqual(len(page.ax.patches), 0)
        hw.plt.close(page.fig)

    def test_the_config_sets_it(self):
        from tgsolver.service import Service

        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as d, mock.patch.object(hw, "SIGNATURE", hw.SIGNATURE):
            cfg.update(data_dir=d, mirror=[], page_signature="@boshqa")
            svc = Service(cfg)
            svc.store.db.close()
            self.assertEqual(hw.SIGNATURE, "@boshqa")


if __name__ == "__main__":
    unittest.main()
