"""tools/measure_m1.py (M1): sampling, answer comparison, budget cap, arm decisions, pairs, safety."""

import unittest
from collections import Counter
from pathlib import Path

from tools import measure_m1 as m

SRC = Path(m.__file__).read_text(encoding="utf-8")


def cand(job, chat, subject, photo):
    return {"job": job, "chat": chat, "subject": subject, "photo": photo}


POOL = (
    [cand(i, "chem1", "chemistry", i % 2 == 0) for i in range(40)]
    + [cand(100 + i, "chem2", "chemistry", False) for i in range(10)]
    + [cand(200 + i, "math1", "math", i % 2 == 0) for i in range(12)]
    + [cand(300 + i, "phys1", "physics", False) for i in range(6)]
)


class Sampling(unittest.TestCase):
    def test_size_and_uniqueness(self):
        s = m.sample_jobs(POOL, 30, seed=1)
        self.assertEqual(len(s), 30)
        self.assertEqual(len({c["job"] for c in s}), 30)

    def test_deterministic_for_a_seed_and_different_for_another(self):
        a = [c["job"] for c in m.sample_jobs(POOL, 30, 1)]
        self.assertEqual(a, [c["job"] for c in m.sample_jobs(POOL, 30, 1)])
        self.assertNotEqual(a, [c["job"] for c in m.sample_jobs(POOL, 30, 2)])

    def test_big_group_cannot_take_the_sample(self):
        s = m.sample_jobs(POOL, 40, 1, per_chat_cap=10)
        self.assertLessEqual(max(Counter(c["chat"] for c in s).values()), 10)

    def test_every_prefix_is_stratified(self):
        s = m.sample_jobs(POOL, 24, 3)
        head = Counter(c["subject"] for c in s[:12])
        self.assertEqual(set(head), {"chemistry", "math", "physics"})  # a prefix is not one subject

    def test_pool_smaller_than_n_returns_everything(self):
        self.assertEqual(len(m.sample_jobs(POOL[:5], 30, 1)), 5)

    def test_subject_of(self):
        self.assertEqual(m.subject_of("TVfizika_group"), "physics")
        self.assertEqual(m.subject_of("Oliy_Matematika_fizika_guruhi"), "physics")
        self.assertEqual(m.subject_of("Kimyo_Sertifikat_Chat"), "chemistry")
        self.assertEqual(m.subject_of("Ozodbek_ximik11"), "chemistry")
        self.assertEqual(m.subject_of("oliy_matematika_tv"), "math")
        self.assertEqual(m.subject_of("8761962637"), "other")


class Compare(unittest.TestCase):
    def test_same_values_in_other_notation(self):
        self.assertEqual(m.compare("x = 8", "8"), "same")
        self.assertEqual(m.compare("0,5", "0.5"), "same")
        self.assertEqual(m.compare("3/4", "\\frac{3}{4}"), "same")
        self.assertEqual(m.compare("3/4", "0,75"), "same")
        self.assertEqual(m.compare("1,2*10^3 g", "1200 g"), "same")
        self.assertEqual(m.compare("5 va 3", "3, 5"), "same")  # order does not matter
        self.assertEqual(m.compare("−3", "-3"), "same")  # unicode minus

    def test_rounding_inside_tolerance_is_same_outside_is_diff(self):
        self.assertEqual(m.compare("0.3333", "0.333"), "same")
        self.assertEqual(m.compare("2.5", "2.6"), "diff")

    def test_different_numbers_or_counts_differ(self):
        self.assertEqual(m.compare("8", "9"), "diff")
        self.assertEqual(m.compare("3, 5", "3"), "diff")

    def test_option_letters(self):
        self.assertEqual(m.compare("B", "B)"), "same")
        self.assertEqual(m.compare("(c)", "Javob: C"), "same")
        self.assertEqual(m.compare("В", "B"), "same")  # Cyrillic lookalike
        self.assertEqual(m.compare("B", "C"), "diff")

    def test_text_only_is_unknown_unless_identical(self):
        self.assertEqual(m.compare("isbot talab etiladi", "teorema to'g'ri"), "unknown")
        self.assertEqual(m.compare("Isbot.", "isbot"), "same")

    def test_empty_or_missing_is_unknown(self):
        self.assertEqual(m.compare("", "8"), "unknown")
        self.assertEqual(m.compare("UNREADABLE", "8"), "unknown")

    def test_numbers_are_fractions(self):
        from fractions import Fraction

        self.assertEqual(m.numbers("1,5 va 2"), [Fraction(3, 2), Fraction(2)])


class BudgetCap(unittest.TestCase):
    def test_allows_until_the_next_call_could_cross_the_cap(self):
        b = m.Budget(10.0, spent=8.0)
        b.check(1.9)  # 9.9 <= 10
        with self.assertRaises(m.BudgetExceeded):
            b.check(2.1)  # 10.1 > 10

    def test_reserve_is_kept_for_the_judge(self):
        b = m.Budget(10.0, spent=6.5, reserve=3.0)
        with self.assertRaises(m.BudgetExceeded):
            b.check(1.0)  # a pipeline may not eat the reserve
        b.check(1.0, use_reserve=True)  # the judge may

    def test_add_accumulates_and_ignores_none(self):
        b = m.Budget(5.0)
        b.add(0.5)
        b.add(None)
        self.assertAlmostEqual(b.spent, 0.5)

    def test_spent_is_read_back_from_the_results_file(self):
        self.assertAlmostEqual(m.spent_so_far([{"cost": 1.5}, {"cost": 0.25}, {"x": 1}]), 1.75)

    def test_pipeline_aborts_cleanly_when_over_budget(self):
        calls = []

        def call(*a):
            calls.append(a)
            raise AssertionError("no call may be made over the cap")

        prod = {"SOLVE_SCHEMA": {}, "VERIFY_SCHEMA": {}, "WRITE_IN": {}, "CHECK_IN": {}}
        case = {
            "job": 1,
            "subject": "math",
            "language": "uz",
            "triage": {"kind": "task", "summary": "s"},
        }
        built = {"chat_text": "<chat></chat>", "images": [], "earlier": ""}
        with self.assertRaises(m.BudgetExceeded):
            m.run_pipeline(prod, case, built, "A", m.Budget(1.0, spent=0.9), call=call)
        self.assertEqual(calls, [])


def fake(solve_status="solved", verdicts=("correct",), final="8"):
    """A scripted `call`: returns solve/verify outputs in order and records models and efforts."""
    log, verdicts = [], list(verdicts)

    def call(model, system, text, schema, images, timeout, effort, max_budget):
        log.append((model, effort, max_budget))
        if "final_answer" in schema.get("required", []) or "problem_statement" in schema.get(
            "required", []
        ):
            return (
                {
                    "status": solve_status,
                    "problem_statement": "p",
                    "final_answer": final,
                    "message": "msg",
                    "confidence": 0.9,
                    "figures": [],
                    "reading_changed": False,
                    "disputed": False,
                    "drawing_only": False,
                },
                {"cost": 0.1, "secs": 1.0},
            )
        v = verdicts.pop(0)
        return (
            {
                "verdict": v,
                "independent_answer": "8",
                "issues": "",
                "figure_ok": True,
                "bad_figures": [],
                "statement_matches": True,
                "contradicts_earlier": False,
                "issue_kind": "none",
            },
            {"cost": 0.05, "secs": 1.0},
        )

    return call, log


class Arms(unittest.TestCase):
    prod = {
        "SOLVE_SCHEMA": {"required": ["status", "problem_statement", "final_answer"]},
        "VERIFY_SCHEMA": {"required": ["verdict"]},
        "WRITE_IN": {},
        "CHECK_IN": {},
    }
    case = {
        "job": 7,
        "subject": "math",
        "language": "uz",
        "triage": {"kind": "task", "summary": "s"},
    }
    built = {"chat_text": "<chat></chat>", "images": [], "earlier": ""}

    def run_arm(self, arm, **kw):
        call, log = fake(**kw)
        rec = m.run_pipeline(self.prod, self.case, self.built, arm, m.Budget(45.0), call=call)
        return rec, log

    def test_arm_a_is_opus_default_then_opus_verify(self):
        rec, log = self.run_arm("A")
        self.assertEqual(log, [("opus", None, 1.0), ("opus", None, 0.6)])
        self.assertTrue(rec["final_confirmed"])
        self.assertFalse(rec["escalated"])

    def test_arm_b_solves_with_medium_effort_and_verifies_at_default(self):
        rec, log = self.run_arm("B")
        self.assertEqual(log, [("opus", "medium", 1.0), ("opus", None, 0.6)])

    def test_arm_c_confirmed_does_not_escalate(self):
        rec, log = self.run_arm("C")
        self.assertEqual(log, [("sonnet", "medium", 1.0), ("opus", None, 0.6)])
        self.assertFalse(rec["escalated"])
        self.assertAlmostEqual(rec["cost"], 0.15)

    def test_arm_c_not_confirmed_escalates_to_opus_and_verifies_again(self):
        rec, log = self.run_arm("C", verdicts=("incorrect", "correct"))
        self.assertEqual(
            [x[:2] for x in log],
            [("sonnet", "medium"), ("opus", None), ("opus", None), ("opus", None)],
        )
        self.assertTrue(rec["escalated"])
        self.assertFalse(rec["first_verify_confirmed"])
        self.assertTrue(rec["final_confirmed"])
        self.assertEqual(
            [s["stage"] for s in rec["stages"]], ["solve", "verify", "resolve", "verify2"]
        )

    def test_arm_c_sonnet_without_a_solution_escalates_without_verifying(self):
        call, log = fake(solve_status="cannot_solve")
        rec = m.run_pipeline(self.prod, self.case, self.built, "C", m.Budget(45.0), call=call)
        self.assertEqual([x[0] for x in log], ["sonnet", "opus"])  # no verify of a non-solution
        self.assertTrue(rec["escalated"])
        self.assertFalse(rec["final_confirmed"])

    def test_arm_a_unsolved_is_not_verified_and_not_confirmed(self):
        rec, log = self.run_arm("A", solve_status="need_clarification")
        self.assertEqual(len(log), 1)
        self.assertFalse(rec["final_confirmed"])

    def test_error_is_recorded_with_its_cost(self):
        def call(*a):
            raise m.RunError("boom", cost=0.07, kind="timeout")

        b = m.Budget(45.0)
        rec = m.run_pipeline(self.prod, self.case, self.built, "A", b, call=call)
        self.assertEqual(rec["error"]["kind"], "timeout")
        self.assertAlmostEqual(rec["cost"], 0.07)
        self.assertAlmostEqual(b.spent, 0.07)

    def test_confirmed_rules(self):
        ok = {"verdict": "correct", "statement_matches": True}
        self.assertTrue(m.confirmed(ok))
        self.assertFalse(m.confirmed({"verdict": "unsure", "statement_matches": True}))
        self.assertFalse(m.confirmed({"verdict": "correct", "statement_matches": False}))
        self.assertTrue(
            m.confirmed({"verdict": "incorrect", "issue_kind": "format", "statement_matches": True})
        )
        self.assertFalse(
            m.confirmed({"verdict": "incorrect", "issue_kind": "answer", "statement_matches": True})
        )
        self.assertFalse(m.confirmed(None))


class Pairs(unittest.TestCase):
    sample = [{"job": 1, "reference": "8", "subject": "math", "photo": False}]

    @staticmethod
    def rec(arm, run, answer, job=1):
        return {
            "kind": "pipeline",
            "job": job,
            "arm": arm,
            "run": run,
            "final_status": "solved",
            "final_answer": answer,
            "final_confirmed": True,
            "first_verify_confirmed": True,
            "escalated": False,
            "cost": 0.1,
            "secs": 1.0,
            "stages": [],
        }

    def test_pairs_cover_reference_cross_and_noise(self):
        res = [
            self.rec("A", 1, "8"),
            self.rec("A", 2, "9"),
            self.rec("B", 1, "8"),
            self.rec("C", 1, "8"),
        ]
        pairs = {p["id"]: p for p in m.build_pairs(self.sample, res)}
        self.assertEqual(pairs["1|ref|A2"]["prog"], "diff")
        self.assertEqual(pairs["1|A1|B1"]["prog"], "same")
        self.assertEqual(pairs["1|A1|A2"]["type"], "noise")
        self.assertNotIn("1|B1|B2", pairs)  # no second B run
        self.assertEqual(sum(p["type"] == "cross" for p in pairs.values()), 3)

    def test_errored_or_unsolved_runs_make_no_pairs(self):
        bad = dict(self.rec("A", 1, "8"), error={"kind": "timeout"})
        unsolved = dict(self.rec("B", 1, "8"), final_status="cannot_solve")
        self.assertEqual(m.build_pairs(self.sample, [bad, unsolved]), [])

    def test_settle_keeps_same_and_uses_judge_for_the_rest(self):
        res = [self.rec("A", 1, "8"), self.rec("A", 2, "9")]
        pairs = m.build_pairs(self.sample, res)
        final = m.settle(pairs, {"1|ref|A2": True})
        self.assertIs(final["1|ref|A1"], True)  # programmatic same
        self.assertIs(final["1|ref|A2"], True)  # judge overrides a numeric diff
        self.assertIsNone(final["1|A1|A2"])  # diff, not judged yet

    def test_report_has_no_message_text(self):
        res = [
            dict(
                self.rec("A", 1, "8"),
                stages=[{"stage": "solve", "problem_statement": "SECRET TASK TEXT"}],
            ),
            self.rec("B", 1, "8"),
            self.rec("C", 1, "8"),
        ]
        text = m.render_report(self.sample, res, {})
        self.assertNotIn("SECRET TASK TEXT", text)
        self.assertIn("reference match", text)


class Stats(unittest.TestCase):
    def test_wilson_bounds(self):
        lo, hi = m.wilson(15, 16)
        self.assertAlmostEqual(lo, 0.717, places=2)
        self.assertAlmostEqual(hi, 0.989, places=2)
        self.assertEqual(m.wilson(0, 0), (0.0, 0.0))

    def test_mcnemar(self):
        self.assertEqual(m.mcnemar_exact(0, 0), 1.0)
        self.assertAlmostEqual(m.mcnemar_exact(0, 5), 0.0625)
        self.assertEqual(m.mcnemar_exact(3, 3), 1.0)


class Safety(unittest.TestCase):
    def test_child_env_drops_anthropic_and_claude_variables(self):
        env = {
            "PATH": "p",
            "ANTHROPIC_API_KEY": "x",
            "CLAUDE_EFFORT": "max",
            "CLAUDECODE": "1",
            "HOME": "h",
        }
        self.assertEqual(m.child_env(env), {"PATH": "p", "HOME": "h"})

    def test_command_has_no_tools_no_mcp_and_the_extra_flags(self):
        cmd = m.build_cmd("sonnet", {"type": "object"}, "f.md", effort="medium", max_budget=1.0)
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")
        self.assertIn("--strict-mcp-config", cmd)
        self.assertEqual(cmd[cmd.index("--effort") + 1], "medium")
        self.assertEqual(cmd[cmd.index("--max-budget-usd") + 1], "1.0")
        self.assertNotIn("--effort", m.build_cmd("opus", {}, "f.md"))

    def test_source_never_reaches_telegram_or_writes_the_live_db(self):
        body = "\n".join(
            line
            for line in SRC.splitlines()
            if not line.startswith("FORBIDDEN") and not line.lstrip().startswith('"DELETE')
        )
        for word in (
            "McpClient",
            "Service(",
            "send_answer",
            "download_media",
            "delete_message",
            "INSERT ",
            "UPDATE ",
            "DELETE FROM",
            "import telegram",
            "pyrogram",
            "kurigram",
        ):
            self.assertNotIn(word, body, word)

    def test_the_live_database_is_only_copied_never_opened(self):
        self.assertEqual(m.DB_COPY.parent.name, "eval-m1")
        self.assertNotIn('Store(HOME / "state.db")', SRC)
        self.assertEqual(SRC.count('"state.db"'), 1)  # the one shutil.copy2 source


class Production(unittest.TestCase):
    def test_schemas_and_language_blocks_are_read_from_service_py(self):
        prod = m.load_production()
        self.assertIn("final_answer", prod["SOLVE_SCHEMA"]["required"])
        self.assertIn("verdict", prod["VERIFY_SCHEMA"]["required"])
        self.assertIn("ru", prod["WRITE_IN"])


if __name__ == "__main__":
    unittest.main()
