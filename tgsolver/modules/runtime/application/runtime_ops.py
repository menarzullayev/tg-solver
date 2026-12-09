"""Counters, timeouts, the locked tool calls and the health tick of the running service."""

import logging
import time
from typing import Any

from tgsolver.modules.runtime.application.state import ServiceState
from tgsolver.modules.solve.application.contracts import (
    TIMEOUT_BASE,
    TIMEOUT_CAP,
)

log = logging.getLogger("tgsolver")


class RuntimeMixin(ServiceState):
    """Counters, timeouts, the locked tool calls and the health tick of the running service."""

    def locked_call(self, tool: Any, args: Any, **kw: Any) -> Any:
        """A Telegram call that must not overlap another send, delete or reaction."""
        with self.tg_lock:
            return self.tg.call(tool, args, **kw)

    def count(self, name: Any, by: Any = 1) -> Any:
        with self.counter_lock:
            self.counters[name] += by

    def counters_line(self) -> Any:
        with self.counter_lock:
            return "counters " + " ".join(f"{k}={v}" for k, v in sorted(self.counters.items()) if v)

    def timeout(self, stage: Any) -> Any:
        """Seconds for a stage: the configured one, never above the run-away cap (solve 300, verify 180)."""
        base = TIMEOUT_BASE.get(stage, stage)
        timeouts = self.cfg.get("timeouts", {})
        value = timeouts.get(stage) or timeouts.get(base)
        cap = {**TIMEOUT_CAP, **self.cfg.get("timeout_caps", {})}.get(base)
        if value and cap:
            return min(value, cap)
        return value or cap or 600

    def health_tick(self, now: Any = None) -> Any:
        """R2: once per poll. Alerts and the 09:00 (Tashkent) report go to drafts_chat as plain notices; a failure
        here is logged and never breaks the loop. Returns the messages that were due."""
        if self.monitor is None or not self.cfg.get("health", True):
            return []
        try:
            return self.monitor.tick(now or time.time(), lambda text: self.send(self.me, text))
        except Exception as e:
            log.warning("health tick failed: %s", e)
            return []
