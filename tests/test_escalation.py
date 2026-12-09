"""DECISION-006 / M1 arm C in Service.process: models.solve (sonnet) first; if the checker (opus) does not confirm it, or it
cannot solve, the same request runs again with models.escalate (opus); the second pass never escalates again."""

from unittest import mock

from rawsql import raw
from tgsolver.modules.solve.infrastructure import llm
from tgsolver import service
from wiring import Base

C_MODELS = {"triage": "haiku", "solve": "sonnet", "verify": "opus", "escalate": "opus"}
BAD = {
    "verdict": "incorrect",
    "independent_answer": "5",
    "issues": "the final answer is wrong",
    "figure_ok": True,
    "bad_figures": [],
    "statement_matches": True,
    "contradicts_earlier": False,
    "issue_kind": "answer",
}
UNSURE = dict(BAD, verdict="unsure")
MISREAD = dict(BAD, verdict="incorrect", statement_matches=False, issue_kind="statement")
FORMAT_ONLY = dict(BAD, issue_kind="format", issues="the Shart. section is incomplete")
STEP_ONLY = dict(BAD, issue_kind="step", issues="a table row is wrong, the answer is right")
OK = dict(BAD, verdict="correct", issue_kind="none", issues="")


class EscalationTest(Base):
    cfg_over = {"models": C_MODELS, "retry_queue": False}

    def stages(self):
        return [(c["name"], c["model"]) for c in self.llm.calls if c["name"] in ("solve", "verify")]

    def test_a_confirmed_sonnet_answer_is_not_escalated(self):
        self.process()
        self.assertEqual(self.stages(), [("solve", "sonnet"), ("verify", "opus")])
        self.assertEqual(self.job()["outcome"], "replied")
        self.assertEqual(self.svc.counters["escalated_unconfirmed"], 0)

    def test_an_unconfirmed_sonnet_answer_is_solved_again_by_opus_and_verified(self):
        self.llm.verify_queue = [BAD]
        self.process()
        self.assertEqual(
            self.stages(),
            [("solve", "sonnet"), ("verify", "opus"), ("solve", "opus"), ("verify", "opus")],
        )
        self.assertEqual(self.outcomes(), ["replied"])  # ONE job row: the second pass finishes it
        self.assertEqual(self.svc.counters["escalated_unconfirmed"], 1)

    def test_unsure_and_a_misread_statement_also_escalate(self):
        for i, first in enumerate((UNSURE, MISREAD)):
            self.llm.calls.clear()
            self.llm.verify_queue = [first]
            self.process(11 + i)
            self.assertEqual(
                [m for n, m in self.stages() if n == "solve"], ["sonnet", "opus"], first["verdict"]
            )

    def test_a_sonnet_cannot_solve_is_tried_by_opus(self):
        self.llm.solve = [self.llm.solved("", status="cannot_solve")]
        self.process()
        self.assertEqual([m for n, m in self.stages() if n == "solve"], ["sonnet", "opus"])
        self.assertEqual(self.job()["outcome"], "replied")
        self.assertEqual(self.svc.counters["escalated_cannot_solve"], 1)

    def test_the_second_pass_never_escalates_again(self):
        self.llm.verify_queue = [BAD, BAD]
        self.process()
        self.assertEqual(
            [m for n, m in self.stages() if n == "solve"], ["sonnet", "opus"]
        )  # no third solve
        self.assertEqual(
            self.job()["outcome"], "draft"
        )  # opus did not confirm either: it goes to Saved
        self.assertEqual(self.svc.counters["escalated_unconfirmed"], 1)

    def test_opus_cannot_solve_in_the_second_pass_is_a_draft_not_a_loop(self):
        self.llm.solve = [
            self.llm.solved("", status="cannot_solve"),
            self.llm.solved("", status="cannot_solve"),
        ]
        self.process()
        self.assertEqual([m for n, m in self.stages() if n == "solve"], ["sonnet", "opus"])
        self.assertEqual(self.job()["outcome"], "draft_cannot_solve")

    def test_a_format_only_complaint_is_not_a_reason_to_pay_for_opus(self):
        self.llm.verify_queue = [FORMAT_ONLY]
        self.process()
        self.assertEqual([m for n, m in self.stages() if n == "solve"], ["sonnet"])
        self.assertEqual(self.svc.counters["escalated_unconfirmed"], 0)

    def test_a_step_error_is_mended_by_the_repairer_not_re_solved_by_opus(self):
        # DECISION-011: the answer is right, one row is wrong: repair + a second check, no second solve
        self.llm.verify_queue = [STEP_ONLY, OK]
        self.process()
        self.assertEqual([m for n, m in self.stages() if n == "solve"], ["sonnet"])
        self.assertEqual(self.job()["outcome"], "replied")
        self.assertEqual(self.svc.counters["escalated_unconfirmed"], 0)
        self.assertEqual(self.svc.counters["step_repaired"], 1)

    def test_a_step_error_the_repair_cannot_mend_is_escalated_to_opus(self):
        self.llm.verify_queue = [STEP_ONLY, BAD, OK]
        self.process()
        self.assertEqual([m for n, m in self.stages() if n == "solve"], ["sonnet", "opus"])
        self.assertEqual(self.svc.counters["escalated_unconfirmed"], 1)

    def test_every_sonnet_call_is_booked_in_usage_even_when_the_pass_is_abandoned(self):
        fake = self.llm

        def run(*a, **k):  # the fake does not spend anything: book a cost like llm.run does
            out = fake(*a, **k)
            llm.record_usage(
                {"input": 1, "cache_create": 0, "cache_read": 0, "output": 1, "cost": 0.01}
            )
            return out

        p = mock.patch.object(service.llm, "run", run)
        p.start()
        self.addCleanup(p.stop)
        self.llm.verify_queue = [BAD]
        self.process()
        stages = [r[0] for r in raw(self.svc.store, "SELECT stage FROM usage ORDER BY rowid")]
        self.assertEqual(stages.count("solve"), 2)
        self.assertEqual(stages.count("verify"), 2)


class EscalationOffTest(Base):
    def test_off_without_models_escalate(self):
        self.svc.cfg["models"] = {"triage": "haiku", "solve": "sonnet", "verify": "opus"}
        self.llm.verify_queue = [BAD]
        self.process()
        self.assertEqual([c["model"] for c in self.llm.calls if c["name"] == "solve"], ["sonnet"])
        self.assertEqual(self.job()["outcome"], "draft")

    def test_off_when_solve_and_escalate_are_the_same_model(self):
        self.svc.cfg["models"] = {
            "triage": "haiku",
            "solve": "opus",
            "verify": "opus",
            "escalate": "opus",
        }
        self.llm.verify_queue = [BAD]
        self.process()
        self.assertEqual([c["model"] for c in self.llm.calls if c["name"] == "solve"], ["opus"])
        self.assertEqual(self.job()["outcome"], "draft")
