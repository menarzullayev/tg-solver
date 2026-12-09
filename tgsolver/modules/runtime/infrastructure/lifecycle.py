"""Why the service stopped, written down (owner decision of 2026-11-10).

On 2026-11-10 at 17:26 the service restarted silently: the log has no line about the old process
ending,
so nothing told whether it was stopped, killed or crashed. Windows' Stop-Process and a closing job
object
end a process without letting it run any code, so the trace is left by the *next* start instead:

- `run.json` holds the running pid, its start and the last time it was alive (updated once a
minute);
  a clean exit removes it. Found at start, it means the last run ended without stopping.
- `stop.ps1` writes `stop.request` before it kills the process, so a requested stop is told apart
from
  a kill or a crash.
- A fatal error of the interpreter itself goes to `crash.log` (faulthandler); an exception that
escapes
  main, a signal and a normal exit are logged with their reason.
"""

import atexit
import faulthandler
import json
import logging
import os
import signal
import sys
import time
import traceback
from datetime import datetime
from typing import Any, cast

log = logging.getLogger("tgsolver")

HEARTBEAT_SECONDS = 60
RUN_MARK = "--- run pid="


def _when(ts: Any) -> Any:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S") if ts else "?"


def boot_time() -> Any:
    """When the computer last started (epoch seconds), or None. A run that began before it was
    ended by
    the restart (measured 2026-11-10: the 17:26 and 18:15 "kills" were a power loss and Windows
    Update)."""
    try:
        if os.name == "nt":
            import ctypes

            k32 = cast(Any, ctypes).WinDLL("kernel32")  # Windows only: mypy on Linux has no WinDLL
            k32.GetTickCount64.restype = ctypes.c_ulonglong
            return time.time() - k32.GetTickCount64() / 1000.0
        return time.time() - cast(Any, time).clock_gettime(cast(Any, time).CLOCK_BOOTTIME)
    except Exception:
        return None


class Lifecycle:
    def __init__(
        self, data_dir: Any, clock: Any = time.time, pid: Any = None, booted: Any = boot_time
    ) -> None:
        self.data_dir = data_dir
        self.booted = booted
        self.run_file = data_dir / "run.json"
        self.stop_file = data_dir / "stop.request"
        self.crash_file = data_dir / "crash.log"
        self.clock = clock
        self.pid = pid or os.getpid()
        self.started = None
        self.beat_at = 0.0
        self.ended = False
        self._crash_handle: Any = None

    # ---------- start

    def begin(self) -> Any:
        """Report how the previous run ended, then mark this one as running."""
        self.report_previous()
        self.started = self.clock()
        self._write(self.started)
        try:
            self.stop_file.unlink()
        except OSError:
            pass

    def report_previous(self) -> Any:
        try:
            prev = json.loads(self.run_file.read_text(encoding="utf-8"))
        except OSError, ValueError:
            return None  # the last run stopped cleanly, or there was none
        if not isinstance(prev, dict) or prev.get("pid") == self.pid:
            return None
        stop = self._stop_request()
        if stop and stop.get("pid") == prev.get("pid"):
            line = (
                f"previous run pid={prev.get('pid')} was stopped by {stop.get('by', 'stop.ps1')} "
                f"at {_when(stop.get('at'))}"
            )
            log.info(line)
            return line
        boot = self.booted()
        if boot and prev.get("started") and boot > float(prev["started"]):
            line = (
                f"previous run pid={prev.get('pid')} (last alive {_when(prev.get('alive'))}) ended with the "
                f"computer: it started again at {_when(boot)}"
            )
            log.warning(line)
            return line
        crash = self._crash_tail(since=prev.get("started"))
        line = (
            f"previous run pid={prev.get('pid')} (started {_when(prev.get('started'))}, last alive "
            f"{_when(prev.get('alive'))}) ended without stopping: killed from outside or crashed"
            + (f"; crash.log: {crash}" if crash else "")
        )
        log.warning(line)
        return line

    def _stop_request(self) -> Any:
        try:
            data = json.loads(self.stop_file.read_text(encoding="utf-8-sig"))
            return data if isinstance(data, dict) else None
        except OSError, ValueError:
            return None

    def _crash_tail(self, since: Any) -> Any:
        """The last line of crash.log when it was written during the previous run."""
        try:
            if since and self.crash_file.stat().st_mtime < float(since):
                return ""
            lines = [
                l.strip()
                for l in self.crash_file.read_text(encoding="utf-8", errors="replace").splitlines()
                if l.strip() and not l.startswith(RUN_MARK)
            ]  # each run's own header is no crash
            return lines[-1][:200] if lines else ""
        except OSError:
            return ""

    # ---------- running

    def heartbeat(self) -> Any:
        now = self.clock()
        if now - self.beat_at >= HEARTBEAT_SECONDS:
            self.beat_at = now
            self._write(now)

    def _write(self, alive: Any) -> Any:
        try:
            tmp = self.run_file.with_suffix(".tmp")
            tmp.write_text(
                json.dumps({"pid": self.pid, "started": self.started, "alive": alive}),
                encoding="utf-8",
            )
            os.replace(tmp, self.run_file)
        except OSError as e:
            log.warning("run.json not written: %s", e)

    # ---------- end

    def end(self, reason: Any) -> Any:
        if self.ended:
            return
        self.ended = True
        log.info("stopping: %s", reason)
        try:
            self.run_file.unlink()
        except OSError:
            pass

    def install(self) -> Any:
        """Record fatal interpreter errors, uncaught exceptions, signals and the normal exit."""
        try:
            self._crash_handle = open(self.crash_file, "a", encoding="utf-8")
            self._crash_handle.write(f"{RUN_MARK}{self.pid} started {_when(self.clock())}\n")
            self._crash_handle.flush()
            faulthandler.enable(file=self._crash_handle)
        except OSError as e:
            log.warning("crash.log not opened: %s", e)
        previous_hook = sys.excepthook

        def on_uncaught(kind: Any, value: Any, tb: Any) -> Any:
            log.critical(
                "uncaught %s: %s\n%s",
                kind.__name__,
                value,
                "".join(traceback.format_tb(tb))[-2000:],
            )
            self.end(f"uncaught {kind.__name__}")
            previous_hook(kind, value, tb)

        sys.excepthook = on_uncaught
        for name in ("SIGTERM", "SIGINT", "SIGBREAK"):
            sig = getattr(signal, name, None)
            if sig is not None:
                try:
                    signal.signal(sig, self._on_signal)
                except OSError, ValueError:
                    pass
        atexit.register(lambda: self.end("exit"))

    def _on_signal(self, signum: Any, _frame: Any) -> Any:
        self.end(f"signal {signal.Signals(signum).name}")
        sys.exit(0)
