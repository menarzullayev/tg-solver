"""Counters of the language gate: in-memory, thread-safe (0007 L3 PR G)."""

import threading
from collections.abc import Iterable

from tgsolver.modules.solve.domain.langcheck_rules import (
    COUNTER_NAMES,
    Resolved,
    problem_codes,
)


class Counters:
    """Thread-safe in-memory counters for the language gate.

    The caller decides when to log snapshot().
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._n: dict[str, int] = dict.fromkeys(COUNTER_NAMES, 0)

    def bump(self, name: str, by: int = 1) -> None:
        with self._lock:
            self._n[name] = self._n.get(name, 0) + by

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(self._n)

    def note_resolved(self, r: Resolved) -> None:
        self.bump(
            {"override": "expected_override", "detected": "expected_detected"}.get(
                r.source, "expected_none"
            )
        )
        if r.lang:
            self.bump("lang_" + r.lang.replace("-", "_"))

    def note_lint(self, problems: Iterable[object]) -> None:
        self.bump("lint_problem" if problems else "lint_ok")
        for c in problem_codes(problems):
            self.bump("problem_" + c)

    def line(self) -> str:
        """One log line: only non-zero counters, e.g. 'langcheck lint_ok=12'."""
        s = self.snapshot()
        return "langcheck " + " ".join(f"{k}={v}" for k, v in sorted(s.items()) if v)
