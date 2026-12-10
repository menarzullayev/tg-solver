"""Every log line of a job says whose request it was (0008.76); the error line too."""

import io
import json
import logging

from wiring import GROUP, HER, Base

from tgsolver.modules.runtime.infrastructure.logging_setup import configure_logging


class JobContextTest(Base):
    def test_the_error_line_of_a_failing_job_carries_its_context(self) -> None:
        def boom(batch: object) -> None:
            raise RuntimeError("boom")

        self.svc.process = boom
        self.svc.poll = lambda: None
        self.add(11)
        root = logging.getLogger()
        before = list(root.handlers), root.level
        out = io.StringIO()
        try:
            configure_logging("INFO", stream=out)
            self.svc.cycle()  # the real queue and its worker thread
            logging.getLogger("tgsolver").info("after the job")
        finally:
            root.handlers[:], root.level = before
        lines = [json.loads(x) for x in out.getvalue().splitlines()]
        error = next(x for x in lines if x["level"] == "error")
        got = {k: error.get(k) for k in ("chat_id", "user_id", "message_id", "handler")}
        want = {"chat_id": GROUP, "user_id": HER, "message_id": 11, "handler": "request"}
        if got != want or "boom" not in error["exception"]:
            raise AssertionError(f"{error}")
        if "handler" in lines[-1]:
            raise AssertionError(f"the context outlived its job: {lines[-1]}")
