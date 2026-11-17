"""2026-11-17, oliy_matematika_tv 2746448: Sonnet put `{"message": "...", "figures": []}` into the `message` field, so the
posted draft was raw JSON and neither the format check nor the repair could save it. Owner chose: open it and count it."""
import json

import pytest

from tgsolver.service import unwrap_json_message
from wiring import Base, GOOD_UZ

NO_ESCALATION = {"triage": "haiku", "solve": "opus", "verify": "opus"}


def solved(message, figures=()):
    return {"status": "solved", "message": message, "figures": list(figures)}


def test_a_wrapped_answer_is_opened():
    out, changed = unwrap_json_message(solved(json.dumps({"message": "# Javob\n\n$x=1$", "figures": []})))
    assert changed and out["message"] == "# Javob\n\n$x=1$"


def test_figures_inside_the_wrapper_are_kept_when_the_outer_has_none():
    fig = {"n": 1}
    out, _ = unwrap_json_message(solved(json.dumps({"message": "ok", "figures": [fig]})))
    assert out["figures"] == [fig]


def test_the_outer_figures_win():
    outer = {"n": 9}
    out, _ = unwrap_json_message(solved(json.dumps({"message": "ok", "figures": [{"n": 1}]}), [outer]))
    assert out["figures"] == [outer]


@pytest.mark.parametrize("text", [
    GOOD_UZ,                                            # an ordinary answer
    "{x | x > 0} to'plam\n\nJavob: $x>0$",              # starts with a brace but is not JSON
    '{"message": ""}',                                  # nothing inside
    '{"message": 5}',                                   # not text
    '{"answer": "4"}',                                  # no message key
    "[1, 2, 3]",
    '{"message": "a"} qo\'shimcha matn',                # JSON followed by more text: not a pure wrapper
    "",
])
def test_everything_else_is_left_alone(text):
    s = solved(text)
    out, changed = unwrap_json_message(s)
    assert not changed and out is s


def test_a_non_string_message_does_not_crash():
    assert unwrap_json_message({"status": "solved", "message": None})[1] is False


class WiredTest(Base):
    cfg_over = {"models": NO_ESCALATION, "retry_queue": False}

    def test_a_wrapped_solution_is_posted_as_the_inner_text(self):
        self.llm.solve = [self.llm.solved(json.dumps({"message": GOOD_UZ, "figures": []}))]
        self.process()
        self.assertEqual(self.job()[0], "replied")
        self.assertEqual(self.svc.counters["unwrapped_json"], 1)
        sent = "".join(self.tg.texts("grp"))
        self.assertIn("Misol", sent)
        self.assertNotIn('"message"', sent)

    def test_an_ordinary_solution_is_not_counted(self):
        self.process()
        self.assertEqual(self.svc.counters["unwrapped_json"], 0)
