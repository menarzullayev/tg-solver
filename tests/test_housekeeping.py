"""Owner decision of 2026-11-09: notebook pages and the photo cache are kept for one day."""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from tgsolver.modules.runtime.infrastructure import housekeeping as hk

CFG = {"keep_pages_hours": 24, "keep_media_hours": 24}


def make(path, age_hours, now):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * 10)
    t = now - age_hours * 3600
    os.utime(path, (t, t))
    return path


class PruneTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d, self.now = Path(tmp.name), time.time()

    def test_old_pages_and_photos_go_new_ones_stay(self):
        old_page = make(self.d / "handwrite" / "g_1_1_1.png", 25, self.now)
        new_page = make(self.d / "handwrite" / "g_2_1_1.png", 2, self.now)
        old_photo = make(self.d / "media" / "g_5.jpg", 30, self.now)
        new_photo = make(self.d / "media" / "g_6.jpg", 23, self.now)
        done = hk.prune(self.d, CFG, self.now)
        self.assertFalse(old_page.exists())
        self.assertFalse(old_photo.exists())
        self.assertTrue(new_page.exists() and new_photo.exists())
        self.assertEqual(done, {"handwrite": (1, 10), "media": (1, 10)})

    def test_everything_else_is_never_touched(self):
        kept = [
            make(self.d / name, 500, self.now)
            for name in (
                "state.db",
                "runtime.json",
                "service.log",
                "jobs/g_1.json",
                "figures/g_1_1.png",
                "mirror/srv/c_1/a.jpg",
                "media/sub/old.jpg",
                "eval-drafts/plan.json",
            )
        ]
        hk.prune(self.d, CFG, self.now)
        self.assertTrue(all(p.exists() for p in kept), [p for p in kept if not p.exists()])

    def test_no_setting_means_no_deleting(self):
        page = make(self.d / "handwrite" / "p.png", 1000, self.now)
        hk.prune(self.d, {}, self.now)
        self.assertTrue(page.exists())

    def test_the_pruner_runs_at_most_once_an_hour(self):
        pr = hk.Pruner(self.d, CFG)
        self.assertIsNotNone(pr.tick(self.now))
        self.assertIsNone(pr.tick(self.now + 600))
        self.assertIsNotNone(pr.tick(self.now + 3601))

    def test_config_keeps_one_day(self):
        cfg = json.loads(
            (Path(__file__).resolve().parent.parent / "config.json").read_text(encoding="utf-8")
        )
        self.assertEqual((cfg["keep_pages_hours"], cfg["keep_media_hours"]), (24, 24))


if __name__ == "__main__":
    unittest.main()
