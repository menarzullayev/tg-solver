"""Characterization of product.solve_task: the stage flow and the verified/reasons rules.

The model (llm.run) and the phone-layout lint are replaced with scripted fakes, so these tests pin
the pipeline's decisions, not the model's answers.
"""

from unittest import mock

from tgsolver.modules.solve.domain import llm_errors
from tgsolver.modules.solve.infrastructure import llm, product

SOLVED = {
    "status": "solved",
    "problem_statement": "2x+1=5",
    "final_answer": "x=2",
    "message": "## Javob\nx=2",
    "confidence": 0.9,
    "reading_changed": False,
}
GOOD_VERIFY = {
    "verdict": "correct",
    "independent_answer": "x=2",
    "issues": "",
    "statement_matches": True,
}
NO_LINT = mock.Mock(return_value=[])


class FakeRun:
    """Scripted llm.run: returns or raises the given results in call order."""

    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    def __call__(self, model, system, user, schema, imgs=(), timeout=600):
        self.calls.append((model, user))
        llm.last_usage = {"cost": 0.25}
        r = self.results.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def solve(fake, lint=NO_LINT, images=("a.jpg",), text="caption", **kw):
    with (
        mock.patch.object(product.llm, "run", fake),
        mock.patch.object(product, "lint_reply", lint),
    ):
        return product.solve_task(list(images), text, **kw)


def test_verified_when_checker_agrees_and_confidence_is_high():
    res = solve(FakeRun(SOLVED, GOOD_VERIFY))
    assert res["status"] == "solved"
    assert res["verified"] is True
    assert res["reasons"] == []
    assert res["final_answer"] == "x=2"
    assert res["verdict"] == "correct"
    assert [s["stage"] for s in res["stages"]] == ["solve", "verify"]


def test_model_names_and_caption_reach_the_prompts():
    fake = FakeRun(SOLVED, GOOD_VERIFY)
    solve(fake, models={"solve": "sonnet", "verify": "haiku"})
    assert fake.calls[0][0] == "sonnet"
    assert fake.calls[1][0] == "haiku"
    assert "NEW id=1 Student: caption [image 1]" in fake.calls[0][1]


def test_no_caption_and_no_image_has_no_colon_or_image_tag():
    fake = FakeRun(SOLVED, GOOD_VERIFY)
    solve(fake, images=(), text="")
    assert "NEW id=1 Student:\n" in fake.calls[0][1]
    assert "[image" not in fake.calls[0][1]


def test_non_solved_status_skips_verification():
    res = solve(FakeRun({"status": "need_clarification", "message": "?", "question": "Qaysi?"}))
    assert res["status"] == "need_clarification"
    assert res["verified"] is False
    assert res["question"] == "Qaysi?"
    assert len(res["stages"]) == 1


def test_solve_llm_error_returns_error_status_not_raise():
    res = solve(FakeRun(llm_errors.LLMError("boom")))
    assert res["status"] == "error"
    assert res["error"] == "boom"
    assert res["message"] == ""


def test_verify_llm_error_keeps_message_and_statement():
    res = solve(FakeRun(SOLVED, llm_errors.LLMError("timeout")))
    assert res["status"] == "error"
    assert res["message"] == SOLVED["message"]
    assert res["problem_statement"] == "2x+1=5"


def test_lint_problem_triggers_one_repair_pass_and_its_message_is_used():
    lints = iter([["too wide"], []])
    repaired = {"message": "## Javob\nx = 2 (short)"}
    res = solve(
        FakeRun(SOLVED, repaired, GOOD_VERIFY),
        lint=mock.Mock(side_effect=lambda msg, ln: next(lints)),
    )
    assert res["verified"] is True
    assert res["message"] == repaired["message"]
    assert [s["stage"] for s in res["stages"]] == ["solve", "repair", "verify"]


def test_lint_still_failing_after_repair_is_a_reason_not_verified():
    lints = iter([["too wide"], ["still wide"]])
    res = solve(
        FakeRun(SOLVED, {"message": "m2"}, GOOD_VERIFY),
        lint=mock.Mock(side_effect=lambda msg, ln: next(lints)),
    )
    assert res["verified"] is False
    assert any("telefon formatiga" in r for r in res["reasons"])


def test_checker_disagreement_low_confidence_and_statement_mismatch_are_reasons():
    verdict = {
        "verdict": "incorrect",
        "independent_answer": "x=3",
        "issues": "sign error",
        "statement_matches": False,
    }
    res = solve(FakeRun(dict(SOLVED, confidence=0.2), verdict))
    assert res["verified"] is False
    assert res["verdict"] == "incorrect"
    assert res["independent_answer"] == "x=3"
    assert res["reasons"][0] == "tekshiruvchi: incorrect — sign error"
    assert "shart rasmga mos emas" in res["reasons"]
    assert "ishonch past (0.2)" in res["reasons"]


def test_statement_matches_defaults_to_true_when_missing():
    verdict = {"verdict": "correct", "independent_answer": "x=2", "issues": ""}
    assert solve(FakeRun(SOLVED, verdict))["verified"] is True


def test_reading_changed_becomes_a_warning_not_a_reason():
    res = solve(FakeRun(dict(SOLVED, reading_changed=True), GOOD_VERIFY))
    assert res["verified"] is True
    assert "reading" in res["warnings"]


def test_chem_and_calc_checks_add_warnings():
    with (
        mock.patch.object(product.chem, "check", return_value=["x"]),
        mock.patch.object(product.arith, "check", return_value=[]),
        mock.patch.object(product.bio, "check", return_value=["y"]),
    ):
        res = solve(FakeRun(SOLVED, GOOD_VERIFY))
    assert res["warnings"] == ["chem", "calc"]
    assert res["verified"] is True


def test_cost_is_summed_over_stages():
    res = solve(FakeRun(SOLVED, GOOD_VERIFY))
    assert res["cost_usd"] == 0.5
    assert [s["cost"] for s in res["stages"]] == [0.25, 0.25]


def test_missing_usage_costs_zero():
    fake = FakeRun(SOLVED, GOOD_VERIFY)

    def no_cost(*a, **k):
        llm.last_usage = None
        return fake.results.pop(0)

    res = solve(mock.Mock(side_effect=no_cost), images=(), text="")
    assert res["cost_usd"] == 0.0
    assert res["verified"] is True


def test_cost_helper_treats_bad_values_as_zero():
    llm.last_usage = {"cost": "n/a"}
    assert product._cost() == 0.0
    llm.last_usage = {"cost": None}
    assert product._cost() == 0.0
    llm.last_usage = {"cost": 0.125}
    assert product._cost() == 0.125
    llm.last_usage = None
    assert product._cost() == 0.0
