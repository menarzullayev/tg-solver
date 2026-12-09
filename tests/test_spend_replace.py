"""2026-11-21: os.replace on api_spend.json hit WinError 5 and failed a whole job; booking retries and never raises."""

import os
import tempfile
import unittest
from unittest import mock

from tgsolver.modules.solve.infrastructure import llm_api


class BookRetryTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.saved = dict(llm_api._state)
        self.addCleanup(lambda: llm_api._state.update(self.saved))
        llm_api._state["data_dir"] = self.dir.name

    def test_a_blocked_replace_is_retried(self):
        real = os.replace
        calls = []

        def flaky(a, b):
            calls.append(1)
            if len(calls) < 3:
                raise PermissionError(5, "Access is denied")
            return real(a, b)

        with (
            mock.patch.object(llm_api.os, "replace", flaky),
            mock.patch.object(llm_api.time, "sleep"),
        ):
            llm_api.book(0.5)
        self.assertEqual(len(calls), 3)
        self.assertAlmostEqual(llm_api.spent_today(), 0.5)

    def test_a_replace_that_never_works_does_not_raise(self):
        with (
            mock.patch.object(llm_api.os, "replace", side_effect=PermissionError(5, "denied")),
            mock.patch.object(llm_api.time, "sleep"),
        ):
            llm_api.book(0.5)  # no exception


if __name__ == "__main__":
    unittest.main()
