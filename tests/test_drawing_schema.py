"""FIGURE_SCHEMA keeps master's exact content, so the model output contract does not drift."""

import hashlib
import json

from tgsolver.modules.drawing.domain.schema import FIGURE_SCHEMA
from tgsolver.modules.drawing.infrastructure import figure

EXPECTED_SHA256 = "b3818a7ce8d6f1a10276adb849c046edfac002a0a079fddd75b76c883a0adc0e"


def test_figure_schema_matches_master() -> None:
    digest = hashlib.sha256(
        json.dumps(FIGURE_SCHEMA, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    if digest != EXPECTED_SHA256:
        raise AssertionError(f"FIGURE_SCHEMA changed: {digest}")


def test_figure_module_uses_the_same_schema() -> None:
    if figure.FIGURE_SCHEMA is not FIGURE_SCHEMA:
        raise AssertionError("figure.FIGURE_SCHEMA is not the schema module's object")
