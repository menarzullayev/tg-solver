"""The system prompt must not travel on the command line: solve.md + format.md + figure.md grew past the
32767-character Windows limit and every solve failed with WinError 206 (2026-11-09: oliy_matematika_tv
2746238, TVfizika_group 211275)."""

import json
import os
import subprocess
import unittest
from unittest import mock

from tgsolver.modules.solve.domain import llm_errors
from tgsolver.modules.solve.infrastructure import llm

RESULT = json.dumps(
    {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "structured_output": {"ok": True},
        "result": "",
        "total_cost_usd": 0,
        "usage": {},
    }
)


class ArgsTest(unittest.TestCase):
    def test_a_long_prompt_goes_in_a_file(self):
        system = "x" * 40000
        seen = {}

        def fake_run(cmd, **kw):
            seen["cmd"] = cmd
            path = cmd[cmd.index("--system-prompt-file") + 1]
            with open(path, encoding="utf-8") as f:
                seen["file"] = f.read()
            seen["path"] = path
            return subprocess.CompletedProcess(cmd, 0, stdout=RESULT + "\n", stderr="")

        with mock.patch.object(llm.subprocess, "run", side_effect=fake_run):
            try:
                llm.run("haiku", system, "2+2?", {"type": "object"})
            except llm_errors.LLMError:
                pass  # only the arguments matter here
        self.assertNotIn("--system-prompt", seen["cmd"])
        self.assertLess(sum(len(a) for a in seen["cmd"]), 32767 - 5000)
        self.assertEqual(seen["file"], system)
        self.assertFalse(os.path.exists(seen["path"]))  # the file is removed afterwards


if __name__ == "__main__":
    unittest.main()
