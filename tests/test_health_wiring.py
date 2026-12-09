"""DECISION-006 R2 wired into the service loop: Monitor.tick once per poll, sent to drafts_chat, never breaking the loop."""

import datetime as dt
import json
import logging
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from tgsolver.modules.runtime.infrastructure import health
from tgsolver import service
from wiring import ROOT, Base, make_config
from tgsolver.modules.runtime.domain import health_rules


def log_line(ts, level, text):
    return f"{dt.datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M:%S')},123 {level} {text}\n"


class TickTest(Base):
    def setUp(self):
        super().setUp()
        self.svc.monitor = health.Monitor(
            self.svc.data, self.svc.data / "state.db", drafts_chat=self.svc.me
        )

    def test_three_infra_errors_in_ten_minutes_alert_the_drafts_chat(self):
        now = time.time()
        (self.svc.data / "service.log").write_text(
            "".join(
                log_line(
                    now - 30 * k, "WARNING", "batch ('g', 1) failed: server closed the connection"
                )
                for k in range(1, 4)
            ),
            encoding="utf-8",
        )
        sent = self.svc.health_tick(now)
        self.assertTrue(
            any(
                "infra" in t.lower() or "server closed" in t.lower() or "connection" in t.lower()
                for t in sent
            ),
            sent,
        )
        texts = self.tg.texts("me")
        self.assertEqual(texts, sent)  # the alert went to drafts_chat, as one message each
        self.assertEqual(self.svc.health_tick(now + 5), [])  # throttled: one check a minute

    def test_the_same_alert_is_not_repeated_within_the_hour(self):
        now = time.time()
        (self.svc.data / "service.log").write_text(
            "".join(log_line(now - 30 * k, "WARNING", "timed out waiting") for k in range(1, 4)),
            encoding="utf-8",
        )
        first = self.svc.health_tick(now)
        again = self.svc.health_tick(now + 120)
        self.assertTrue(first)
        self.assertEqual([t for t in again if "infra" in t.lower()], [])

    def test_a_failing_monitor_never_breaks_the_loop(self):
        self.svc.monitor = mock.Mock()
        self.svc.monitor.tick.side_effect = RuntimeError("db locked")
        self.assertEqual(self.svc.health_tick(), [])  # no exception

    def test_a_failing_send_never_breaks_the_loop_and_is_retried(self):
        now = time.time()
        (self.svc.data / "service.log").write_text(
            "".join(log_line(now - 20 * k, "ERROR", "rate limit hit") for k in range(1, 5)),
            encoding="utf-8",
        )
        real = self.tg.call
        self.tg.call = mock.Mock(side_effect=service.McpError("not sent"))
        self.assertEqual(self.svc.health_tick(now), [])
        self.tg.call = real
        self.assertTrue(self.svc.health_tick(now + 61))  # the alert comes back on the next check

    def test_the_daily_report_goes_out_once_after_nine_tashkent(self):
        tz = health_rules.TASHKENT
        day = dt.datetime(2026, 11, 17, 9, 5, tzinfo=tz).timestamp()
        out = self.svc.health_tick(day)
        self.assertEqual(
            len([t for t in out if "hisobot" in t.lower() or "report" in t.lower()]), 1, out
        )
        self.assertEqual(self.svc.health_tick(day + 61), [])
        before_nine = dt.datetime(2026, 11, 18, 8, 59, tzinfo=tz).timestamp()
        self.assertEqual(self.svc.health_tick(before_nine), [])
        later = dt.datetime(2026, 11, 18, 9, 1, tzinfo=tz).timestamp()
        self.assertEqual(len(self.svc.health_tick(later)), 1)

    def test_health_can_be_switched_off_by_config(self):
        self.svc.cfg["health"] = False
        self.assertEqual(
            self.svc.health_tick(
                dt.datetime(2026, 11, 17, 9, 5, tzinfo=health_rules.TASHKENT).timestamp()
            ),
            [],
        )
        self.assertEqual(self.tg.calls, [])

    def test_no_monitor_no_tick(self):
        self.svc.monitor = None
        self.assertEqual(self.svc.health_tick(), [])


class MainLoopTest(unittest.TestCase):
    """main() creates the Monitor (data dir + drafts_chat) and ticks once per poll."""

    def test_main_creates_the_monitor_and_ticks_after_each_cycle(self):
        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            cfgfile = Path(tmp) / "config.json"
            cfgfile.write_text(
                json.dumps(make_config(Path(tmp) / "data", drafts_chat="me")), encoding="utf-8"
            )
            root = logging.getLogger()
            handlers = list(root.handlers)
            seen = {}

            def tick(self_, now=None):
                seen["monitor"] = self_.monitor
                seen["ticks"] = seen.get("ticks", 0) + 1
                return []

            with (
                mock.patch.object(sys, "argv", ["service", "--config", str(cfgfile), "--once"]),
                mock.patch.object(service.Service, "cycle", lambda self_, wait=True: None),
                mock.patch.object(service.Service, "health_tick", tick),
                mock.patch.object(service.lifecycle.Lifecycle, "install", lambda self_: None),
            ):
                try:
                    service.main()
                finally:
                    for h in list(root.handlers):
                        if h not in handlers:
                            root.removeHandler(h)
                            h.close()
        self.assertEqual(seen["ticks"], 1)
        self.assertIsInstance(seen["monitor"], health.Monitor)
        self.assertEqual(seen["monitor"].drafts_chat, "me")
        self.assertEqual(Path(seen["monitor"].data_dir).name, "data")


class StopScriptTest(unittest.TestCase):
    def test_stop_ps1_writes_the_planned_stop_marker_line(self):
        text = (ROOT / "stop.ps1").read_text(encoding="utf-8")
        self.assertIn("Add-Content", text)
        self.assertIn("planned-stops.jsonl", text)
        line = next(
            l for l in text.splitlines() if "planned-stops.jsonl" in l and "Add-Content" in l
        )
        self.assertIn("$request", line)  # the same JSON as stop.request: {pid, at, by}

    def test_the_marker_format_is_read_by_the_monitor(self):
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            (Path(d) / health_rules.PLANNED_FILE).write_text(
                '{"by":"stop.ps1","pid":4242,"at":1794904073}\n', encoding="utf-8"
            )
            self.assertIn(4242, health.planned_pids(d))


if __name__ == "__main__":
    unittest.main()
