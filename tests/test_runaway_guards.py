"""DECISION-006 T1: run-away guards. `claude` 2.1.318 has --effort and --max-budget-usd (checked with `claude --help`)."""

import json
import subprocess
import unittest
from unittest import mock

from tgsolver.modules.solve.infrastructure import llm
from tgsolver import service
from tgsolver.modules.storage.domain import retry_policy
from wiring import Base
from tgsolver.modules.solve.domain import llm_errors

OK = json.dumps(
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
BUDGET = json.dumps(
    {
        "type": "result",
        "subtype": "error_max_budget_usd",
        "is_error": True,
        "terminal_reason": "budget_exhausted",
        "errors": ["Reached maximum budget ($0.05)"],
        "total_cost_usd": 0.07,
        "usage": {
            "input_tokens": 2,
            "cache_creation_input_tokens": 10,
            "cache_read_input_tokens": 5,
            "output_tokens": 3,
        },
    }
)


def run_with(stdout, **kw):
    seen = {}

    def fake(cmd, **k):
        seen["cmd"] = cmd
        seen["timeout"] = k.get("timeout")
        return subprocess.CompletedProcess(cmd, 0, stdout=stdout + "\n", stderr="")

    with mock.patch.object(llm.subprocess, "run", side_effect=fake):
        try:
            out = llm.run("opus", "sys", "text", {"type": "object"}, **kw)
        except llm_errors.LLMError as e:
            out = e
    return seen, out


class CommandLineTest(unittest.TestCase):
    def test_effort_and_budget_reach_the_cli(self):
        seen, out = run_with(OK, effort="medium", max_budget_usd=1.0)
        cmd = seen["cmd"]
        self.assertEqual(cmd[cmd.index("--effort") + 1], "medium")
        self.assertEqual(cmd[cmd.index("--max-budget-usd") + 1], "1")
        self.assertEqual(out, {"ok": True})

    def test_a_fractional_budget_is_written_plainly(self):
        seen, _ = run_with(OK, max_budget_usd=0.05)
        self.assertEqual(seen["cmd"][seen["cmd"].index("--max-budget-usd") + 1], "0.05")

    def test_no_guard_no_flag(self):
        seen, _ = run_with(OK)
        self.assertNotIn("--effort", seen["cmd"])
        self.assertNotIn("--max-budget-usd", seen["cmd"])

    def test_an_unknown_effort_is_refused_not_ignored(self):
        seen, out = run_with(OK, effort="turbo")
        self.assertIsInstance(out, llm_errors.LLMError)
        self.assertNotIn("cmd", seen)

    def test_a_budget_stop_is_a_budget_error_the_retry_queue_never_retries(self):
        _, err = run_with(BUDGET, max_budget_usd=0.05)
        self.assertIsInstance(err, llm_errors.LLMError)
        self.assertIn("budget exceeded", str(err))
        self.assertEqual(retry_policy.classify_error(err), retry_policy.BUDGET)
        self.assertEqual(llm.usage_here()["cost"], 0.07)  # what it spent is still booked

    def test_a_timeout_is_a_timeout_error_with_one_retry(self):
        def boom(cmd, **k):
            raise subprocess.TimeoutExpired(cmd, 300)

        with mock.patch.object(llm.subprocess, "run", side_effect=boom):
            with self.assertRaises(llm_errors.LLMError) as cm:
                llm.run("opus", "s", "t", {}, timeout=300)
        self.assertEqual(retry_policy.classify_error(cm.exception), retry_policy.TIMEOUT)


class ServiceGuardsTest(Base):
    def test_every_stage_gets_its_decided_guard(self):
        want = {
            "triage": (None, 0.05),
            "triage_text": (None, 0.05),
            "solve": ("medium", 1.0),
            "verify": ("medium", 0.6),
            "repair": (None, 0.3),
            "lang_fix": (None, 0.3),
        }
        for stage, (effort, budget) in want.items():
            g = self.svc.guards(stage)
            self.assertEqual((g.get("effort"), g.get("max_budget_usd")), (effort, budget), stage)

    def test_a_real_request_carries_the_guards_to_llm_run(self):
        self.process()
        by = {c["name"]: c["kw"] for c in self.llm.calls}
        self.assertEqual(by["solve"], {"effort": "medium", "max_budget_usd": 1.0})
        self.assertEqual(by["verify"], {"effort": "medium", "max_budget_usd": 0.6})
        self.assertEqual(by["triage"], {"max_budget_usd": 0.05})

    def test_the_guards_can_be_switched_off_by_config(self):
        self.svc.cfg["llm_guards"] = False
        self.process()
        self.assertTrue(all(c["kw"] == {} for c in self.llm.calls))

    def test_config_overrides_one_stage(self):
        self.svc.cfg["budget_usd"] = {"solve": 2.5}
        self.svc.cfg["effort"] = {"solve": "high"}
        self.assertEqual(self.svc.guards("solve"), {"effort": "high", "max_budget_usd": 2.5})
        self.assertEqual(self.svc.guards("verify"), {"effort": "medium", "max_budget_usd": 0.6})

    def test_timeouts_are_capped_in_code_without_touching_config(self):
        self.svc.cfg["timeouts"] = {
            "triage": 180,
            "solve": 900,
            "verify": 600,
        }  # what config.json has today
        self.assertEqual((self.svc.timeout("solve"), self.svc.timeout("verify")), (300, 180))
        self.assertEqual(self.svc.timeout("triage"), 180)
        self.assertEqual(self.svc.timeout("repair"), 300)  # repair used timeouts.solve
        self.svc.cfg["timeouts"]["solve"] = 120  # a smaller config value wins
        self.assertEqual(self.svc.timeout("solve"), 120)

    def test_the_cap_can_be_lifted_by_config(self):
        self.svc.cfg["timeouts"] = {"triage": 180, "solve": 900, "verify": 600}
        self.svc.cfg["timeout_caps"] = {"solve": 900, "verify": 600}
        self.assertEqual((self.svc.timeout("solve"), self.svc.timeout("verify")), (900, 600))

    def test_the_timeouts_reach_the_model_calls(self):
        self.svc.cfg["timeouts"] = {"triage": 180, "solve": 900, "verify": 600}
        self.process()
        by = {c["name"]: c["timeout"] for c in self.llm.calls}
        self.assertEqual((by["solve"], by["verify"], by["triage"]), (300, 180, 180))

    def test_usage_is_booked_per_stage_even_when_the_budget_stopped_the_call(self):
        def stop(model, system, user, schema, images=(), timeout=0, **kw):
            llm.record_usage(
                {"input": 1, "cache_create": 2, "cache_read": 3, "output": 4, "cost": 0.07}
            )
            raise llm_errors.LLMError("opus: budget exceeded (error_max_budget_usd)")

        with mock.patch.object(service.llm, "run", stop), self.assertRaises(llm_errors.LLMError):
            self.svc.ask("grp", 11, "solve", "opus", "s", "t", {}, (), 1)
        row = self.svc.store.usage_report()[0]
        self.assertEqual((row["stage"], row["cost"]), ("solve", 0.07))


if __name__ == "__main__":
    unittest.main()
