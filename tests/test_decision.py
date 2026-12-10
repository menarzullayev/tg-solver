"""The decision of a checked reply: every gate, their order, and the text the owner reads."""

import pytest

from tgsolver.modules.solve.domain.decision import blocking_reason, draft_reason, reply_warnings

SOLVED = {"confidence": 0.95}
VERDICT = {
    "verdict": "correct",
    "issues": "ISSUES",
    "independent_answer": "4",
    "statement_matches": True,
}
OPEN = {
    "has_figures": False,
    "cosmetic": False,
    "forced": False,
    "thread_answers": 0,
    "max_rechecks": 3,
    "has_earlier": False,
    "min_confidence": 0.8,
    "lang_reason": "",
    "problems": [],
    "to_saved": False,
    "live": True,
}


def reason(solved=None, verdict=None, **facts):
    return blocking_reason(SOLVED | (solved or {}), VERDICT | (verdict or {}), **(OPEN | facts))


# one row per gate, in the order the gates are asked: (solved, verdict, facts, reason)
GATES = [
    ({"drawing_only": True}, {}, {}, "chizma so'ralgan, lekin chizma tekshiruvdan o'tmadi"),
    ({}, {"statement_matches": False}, {}, "shart rasmga mos emas: ISSUES"),
    (
        {"disputed": True},
        {},
        {"thread_answers": 4},
        "takroriy e'tiroz: bu javob 3 marta qayta tekshirilgan",
    ),
    (
        {},
        {"contradicts_earlier": True},
        {"has_earlier": True},
        "guruhdagi oldingi javobga zid: ISSUES",
    ),
    (
        {},
        {"verdict": "incorrect"},
        {},
        "tekshiruv: incorrect. ISSUES (tekshiruvchi javobi: 4)",
    ),
    ({"confidence": 0.79}, {}, {}, "ishonch past: 0.79 (chegara 0.8)"),
    ({}, {}, {"lang_reason": "LANG"}, "LANG"),
    ({}, {}, {"problems": ["a", "b", "c", "d"]}, "format telefonga sig'maydi: a; b; c"),
    (
        {},
        {},
        {"to_saved": True},
        "replay rejimi (tekshiruvdan o'tdi, guruhga yuborishga tayyor)",
    ),
    ({}, {}, {"live": False}, "qoralama rejimi (tekshiruvdan o'tdi)"),
]


@pytest.mark.parametrize(("solved", "verdict", "facts", "expected"), GATES)
def test_each_gate_alone_stops_the_reply(solved, verdict, facts, expected):
    assert reason(solved, verdict, **facts) == expected


@pytest.mark.parametrize("first", range(len(GATES)))
def test_the_earlier_gate_names_the_reason(first):
    # every gate from `first` on is closed at once
    solved, verdict, facts = {}, {}, {}
    for s, v, f, _ in reversed(GATES[first:]):
        solved, verdict, facts = solved | s, verdict | v, facts | f
    assert reason(solved, verdict, **facts).split(":")[0] == GATES[first][3].split(":")[0]


@pytest.mark.parametrize(
    ("solved", "verdict", "facts"),
    [
        ({}, {}, {}),
        ({"drawing_only": True}, {}, {"has_figures": True}),
        ({}, {"statement_matches": False}, {"cosmetic": True}),
        ({"disputed": True}, {}, {"thread_answers": 3}),
        ({"disputed": True}, {}, {"thread_answers": 9, "forced": True}),
        ({}, {"contradicts_earlier": True}, {}),
        ({}, {"contradicts_earlier": True}, {"has_earlier": True, "forced": True}),
        ({"disputed": True}, {"contradicts_earlier": True}, {"has_earlier": True}),
        ({"confidence": 0.8}, {}, {}),
    ],
)
def test_the_reply_goes_to_the_group(solved, verdict, facts):
    assert reason(solved, verdict, **facts) == ""


@pytest.mark.parametrize(
    ("solved", "chem", "calc", "cosmetic", "expected"),
    [
        ({}, [], [], False, []),
        ({}, ["x"], [], False, ["chem"]),
        ({}, [], ["x"], False, ["calc"]),
        ({"reading_changed": True}, [], [], False, ["reading"]),
        ({}, [], [], True, ["reading"]),
        ({"reading_changed": True}, ["x"], ["x"], True, ["chem", "calc", "reading"]),
    ],
)
def test_warnings(solved, chem, calc, cosmetic, expected):
    assert reply_warnings(solved, chem=chem, calc=calc, cosmetic=cosmetic) == expected


@pytest.mark.parametrize(
    ("blocked", "assumed", "warnings", "expected"),
    [
        ("", False, [], ""),
        ("", True, ["chem"], ""),  # nothing blocks it: the warning goes into the reply instead
        ("R", False, [], "R"),
        ("R", True, [], "taxmin bilan yechildi: R"),
        ("R", False, ["chem", "reading"], "R (ham: chem, reading)"),
        ("R", True, ["calc"], "taxmin bilan yechildi: R (ham: calc)"),
    ],
)
def test_the_reason_on_the_draft(blocked, assumed, warnings, expected):
    assert draft_reason(blocked, assumed=assumed, warnings=warnings) == expected
