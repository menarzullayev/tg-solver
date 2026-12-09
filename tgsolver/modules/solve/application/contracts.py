"Solve contracts: the JSON schemas and instructions the model is asked with."

from typing import Any, cast

from tgsolver.modules.drawing.domain.schema import FIGURE_SCHEMA

TRIAGE_SCHEMA = {
    "type": "object",
    "required": ["kind", "reason", "reply_to_id", "summary"],
    "properties": {
        "kind": {"type": "string", "enum": ["task", "check", "none"]},
        "reason": {"type": "string"},
        "reply_to_id": {"type": "integer"},
        "summary": {"type": "string"},
    },
}


# a text message's first look, without the photos its author posted earlier
FIRST_LOOK_SCHEMA = {
    **TRIAGE_SCHEMA,
    "properties": {
        **cast(Any, TRIAGE_SCHEMA["properties"]),
        "kind": {"type": "string", "enum": ["task", "check", "none", "needs_image"]},
    },
}


FIRST_LOOK_NOTE = """

This is a first look: photos the same person posted earlier are not shown; they appear as
"[photo, not shown]". Choose "needs_image" when the NEW messages may refer to such a photo (for
example "shuni ishlab bering", "2-misol", "bu to'g'rimi", a correction or an added detail) or when
you cannot decide without seeing it. Otherwise classify as above."""


SOLVE_SCHEMA = {
    "type": "object",
    "required": [
        "status",
        "problem_statement",
        "final_answer",
        "message",
        "confidence",
        "figures",
        "reading_changed",
        "disputed",
        "drawing_only",
    ],
    "properties": {
        "reading_changed": {"type": "boolean"},
        "disputed": {"type": "boolean"},
        "drawing_only": {"type": "boolean"},
        "figures": {"type": "array", "items": FIGURE_SCHEMA},
        "status": {
            "type": "string",
            "enum": ["solved", "solution_is_correct", "need_clarification", "cannot_solve"],
        },
        "problem_statement": {"type": "string"},
        "final_answer": {"type": "string"},
        "message": {"type": "string"},
        "confidence": {"type": "number"},
        "question": {"type": "string"},
        "reading_note": {"type": "string"},
    },
}


VERIFY_SCHEMA = {
    "type": "object",
    "required": [
        "verdict",
        "independent_answer",
        "issues",
        "figure_ok",
        "bad_figures",
        "statement_matches",
        "contradicts_earlier",
        "issue_kind",
        "statement_difference_matters",
    ],
    "properties": {
        "issue_kind": {"type": "string", "enum": ["none", "format", "step", "answer"]},
        "statement_difference_matters": {"type": "boolean"},
        "statement_matches": {"type": "boolean"},
        "contradicts_earlier": {"type": "boolean"},
        "figure_ok": {"type": "boolean"},
        "bad_figures": {"type": "array", "items": {"type": "integer"}},
        "verdict": {"type": "string", "enum": ["correct", "incorrect", "unsure"]},
        "independent_answer": {"type": "string"},
        "issues": {"type": "string"},
    },
}


MAX_FIGURES = 6


# DECISION-006 T1 run-away guards, by stage: (--effort, --max-budget-usd).
# Overridable with config.json
# "effort" / "budget_usd" (same keys), switched off as a whole with "llm_guards": false.
DEFAULT_EFFORT = {"solve": "medium", "solve_assumed": "medium", "verify": "medium"}


DEFAULT_BUDGET = {
    "triage": 0.05,
    "triage_text": 0.05,
    "solve": 1.0,
    "solve_assumed": 1.0,
    "verify": 0.6,
    "repair": 0.3,
    "lang_fix": 0.3,
}


TIMEOUT_CAP = {
    "solve": 300,
    "verify": 180,
}  # seconds; min(config value, cap); config "timeout_caps" overrides


TIMEOUT_BASE = {
    "redraw": "solve",
    "repair": "solve",
    "solve_assumed": "solve",
    "lang_fix": "verify",
}


ASSUMED_NOTE = (
    "Note: this reply was written in assume-and-state mode: the task had one ambiguous value "
    "or word, and the solver chose the most plausible reading and stated it in the "
    "**Shart.** section (and in a one-sentence reading note). Check the solution under that "
    "stated reading, and set statement_matches to false only if the stated reading is not a "
    "plausible reading of the task as written.\n"
    "\n"
)


TAXMIN = "**Taxmin."  # the visible first line of an assume-and-state answer


ASSUME_DIRECTIVE = (
    "\n"
    "\n"
    "Assume-and-state mode (owner decisions of 2026-11-23, DECISION-013): do NOT ask the "
    "person anything.\n"
    "Solve ONLY problems whose condition AND question are fully visible. Never guess what a "
    "cut-off or missing question asks,\n"
    'never invent a "sample" problem for a request without a concrete problem; if no problem '
    "is fully visible, return\n"
    '"need_clarification" (nothing is posted to the group then).\n'
    "If ONE value or word of a visible problem is ambiguous (handwriting, a figure that "
    "could be 7 or 1, a phrase with two\n"
    "meanings), choose the most plausible reading, solve completely under it, write the "
    "chosen reading in the **Shart.**\n"
    "section, put ONE specific sentence in `reading_note` in the reply language (for example "
    "\"Rasmda 7 yoki 1 ko'rinadi:\n"
    '7 olindi."), and set `reading_changed` true. `status` must be "solved". There is no '
    "`**Taxmin.**` line."
)


SITUATION_SYSTEM = (
    "Every drawing of this solution is a chain of computing steps; none shows the situation "
    "(owner,\n"
    "2026-12-08, DECISION-025). For each problem of the solution give ONE drawing of the "
    "situation itself, by the rules\n"
    'below: chemistry a scheme of kind "vessels" (each flask with what is in it and its '
    "amount, what is added on the arrow\n"
    'into it, a gas that leaves as `gas`, the asked quantity with role "result"); physics '
    "the bodies, their positions,\n"
    "forces and motion; geometry the figure; algebra or arithmetic a graph, a number line, a "
    '"tree" or a "sets" scheme of\n'
    'the notions. Never a scheme of kind "chain". `before` is the number (1-based) of the '
    "existing drawing of that problem\n"
    "that the new one goes before. Use only the names and numbers of the solution. `needed` "
    "is true."
)


SITUATION_SCHEMA = {
    "type": "object",
    "required": ["figures"],
    "properties": {
        "figures": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["before", "figure"],
                "properties": {"before": {"type": "integer"}, "figure": FIGURE_SCHEMA},
            },
        }
    },
}


REPAIR_SCHEMA = {
    "type": "object",
    "required": ["message"],
    "properties": {"message": {"type": "string"}},
}


# Groups write in Uzbek unless config.json "languages" names another language for them.
WRITE_IN = {
    "ru": (
        "\n"
        "\n"
        "## Language of this group (overrides everything above about language)\n"
        "\n"
        "Write the whole message in Russian with the usual Russian mathematical terms, also when "
        "the person\n"
        "wrote in another language. Wherever these instructions name Uzbek wording, use Russian: "
        "`**Условие.**`\n"
        'instead of `**Shart.**`, `## Ответ` instead of `## Javob`, "Пример задачи:" instead of '
        '"Namuna misol:".\n'
        "Collapsible summaries are in Russian too. The example above shows the layout only."
    )
}


CHECK_IN = {
    "ru": (
        "\n"
        "\n"
        "This group is answered in Russian by design: the reply's **Условие.** section is the "
        "**Shart.** section\n"
        'named above, and "Пример задачи" is "Namuna misol". Do not count the language as a '
        "mistake."
    )
}
