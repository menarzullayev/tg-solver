"""Some groups limit how often a member may post (decision of 2026-11-05: kimyodan_masalalar_guruh, 1 message per 5 s)."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tgsolver.modules.telegram.domain.mcp_protocol import McpError
from tgsolver.modules.telegram.infrastructure import outbox
from tgsolver.service import Service

ROOT = Path(__file__).resolve().parent.parent
SLOW, OTHER, GAP = "slowgroup", "othergroup", 6


class Clock:
    def __init__(self):
        self.now, self.slept = 1000.0, []

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


class FakeTg:
    def __init__(self, clock, fail=False):
        self.clock, self.fail, self.sends = clock, fail, []

    def call(self, tool, args, timeout=120):
        self.sends.append((tool, args["chat_id"], self.clock.now))
        if self.fail:
            raise McpError("network")
        return {"sent": True, "message_id": 900 + len(self.sends), "photos": 0, "blocks": []}

    def close(self):
        pass


class SendGapTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        cfg.update(data_dir=tmp.name, mirror=[], handwrite=False, send_gap_seconds={SLOW: GAP})
        self.svc = Service(cfg)
        self.addCleanup(self.svc.store.db.close)
        self.clock = Clock()
        self.svc.tg = FakeTg(self.clock)
        patcher = mock.patch.object(outbox, "time", self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)

    def gaps(self, chat):
        times = [t for _, c, t in self.svc.tg.sends if c == chat]
        return [b - a for a, b in zip(times, times[1:])]

    def test_two_messages_to_a_limited_group_wait_for_the_gap(self):
        self.svc.send(SLOW, "birinchi")
        self.svc.send(SLOW, "ikkinchi")
        self.assertEqual(self.gaps(SLOW), [GAP])

    def test_a_long_answer_split_in_parts_keeps_the_gap(self):
        with mock.patch.object(outbox, "split_message", return_value=["a", "b", "c"]):
            self.svc.send(SLOW, "uzun")
        self.assertEqual(self.gaps(SLOW), [GAP, GAP])

    def test_pages_and_files_count_as_messages_too(self):
        png = self.tmp / "f.png"
        png.write_bytes(b"x")
        png.with_suffix(".dxf").write_bytes(b"x")
        self.svc.send(SLOW, "javob")
        self.svc.send_files(SLOW, {1: png})
        self.svc.tg.call = mock.Mock(side_effect=[McpError("no carousel"), "File sent"])
        self.svc.last_send[SLOW] = self.clock.now
        self.svc.send_pages(SLOW, [png])
        self.assertEqual(self.gaps(SLOW), [GAP])
        self.assertEqual(self.clock.slept, [GAP, GAP, GAP])

    def test_a_failed_send_also_starts_the_gap(self):
        self.svc.tg.fail = True
        for _ in range(2):
            with self.assertRaises(McpError):
                self.svc.send(SLOW, "x")
        self.assertEqual(self.gaps(SLOW), [GAP])

    def test_no_wait_once_the_gap_has_passed(self):
        self.svc.send(SLOW, "birinchi")
        self.clock.now += GAP + 1
        self.svc.send(SLOW, "ikkinchi")
        self.assertEqual(self.clock.slept, [])

    def test_other_groups_are_not_slowed(self):
        self.svc.send(SLOW, "x")
        self.svc.send(OTHER, "y")
        self.svc.send(OTHER, "z")
        self.assertEqual(self.gaps(OTHER), [0])
        self.assertEqual(self.clock.slept, [])


class RealConfigTest(unittest.TestCase):
    def test_the_real_group_stays_above_its_five_second_limit(self):
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        self.assertGreater(cfg["send_gap_seconds"]["kimyodan_masalalar_guruh"], 5)


if __name__ == "__main__":
    unittest.main()
