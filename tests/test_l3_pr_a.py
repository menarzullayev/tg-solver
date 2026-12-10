"""PR A checks: prompt texts equal master (SHA-256); moved helpers keep their values."""

import hashlib
import re

from tgsolver import service
from tgsolver.modules.solve.application import prompts
from tgsolver.modules.solve.application.contracts import (
    ASSUME_DIRECTIVE,
    ASSUMED_NOTE,
    FIRST_LOOK_NOTE,
    SITUATION_SYSTEM,
    TAXMIN,
)
from tgsolver.modules.solve.domain import smalltalk
from tgsolver.modules.solve.infrastructure import product
from tgsolver.shared import i18n

# SHA-256 of each prompt text on master 3d84ca1 (computed from the master source).
EXPECTED_SHA = {
    "FIRST_LOOK_NOTE": "1fe457664c15d7054f01bcede3c61e041951b6056f01e194ce289712fe2dbc92",
    "ASSUMED_NOTE": "01354f887ad0472cf94c4cf1173518e54f490ab64313f9eb301580d7c450ee69",
    "TAXMIN": "09f53bfd3a89d06943bd55f9dc48fa6403d10118ecd221fa2a86d2fe5ba5759c",
    "ASSUME_DIRECTIVE": "05d4ecece2f0f45b6f17b189b9d8e144c48b85ac21ddd3cf83374657fb43f0a6",
    "SITUATION_SYSTEM": "4a7e4d8ab447d0bf799196bca163ad983fe6910ef39f4b187676442cddee9a29",
}

# master's SMALL_TALK string before it became a list, and WORD's pattern (ASCII escapes only)
OLD_SMALL_TALK = (
    "rahmat raxmat kattakon katta tashakkur spasibo ha xa yoq yo'q yo\u02bbq ok okay oke mayli "
    "xop xo'p\n"
    "assalomu assalom alaykum aleykum salom hammaga barchaga va valaykum vaalaykum tushundim "
    "tushunarli buldi boldi bo'ldi\n"
    "bo\u02bbldi aka opa ustoz sizi sizga ham juda ko'p kop ko\u02bbp\n"
    "\u0440\u0430\u0445\u043c\u0430\u0442 \u043a\u0430\u0442\u0442"
    "\u0430 \u043a\u0430\u0442\u0430\u043a\u043e\u043d \u0445\u0430 "
    "\u0439\u0443\u043a \u043e\u043a \u043c\u0430\u0439\u043b\u0438 "
    "\u0445\u043e\u043f \u0430\u0441\u0441\u0430\u043b\u043e\u043c"
    "\u0443 \u0430\u043b\u0430\u0439\u043a\u0443\u043c \u0441\u0430"
    "\u043b\u043e\u043c \u0430\u043a\u0430 \u043e\u043f\u0430 \u0443"
    "\u0441\u0442\u043e\u0437 \u0436\u0443\u0434\u0430 \u043a\u0443\u043f\n"
    "\u0441\u043f\u0430\u0441\u0438\u0431\u043e \u0431\u043e\u043b"
    "\u044c\u0448\u043e\u0435 \u0434\u0430 \u043d\u0435\u0442 \u043f"
    "\u0440\u0438\u0432\u0435\u0442 \u0437\u0434\u0440\u0430\u0432"
    "\u0441\u0442\u0432\u0443\u0439\u0442\u0435 \u0445\u043e\u0440"
    "\u043e\u0448\u043e \u043f\u043e\u043d\u044f\u043b \u043f\u043e"
    "\u043d\u044f\u043b\u0430 \u043f\u043e\u043d\u044f\u0442\u043d\u043e"
)
OLD_WORD_PATTERN = "[^\\W\\d_]+(?:['\u02bb\u2019`][^\\W\\d_]+)?"


def _expect(actual: object, expected: object) -> None:
    if actual != expected:  # explicit raise, not assert: the S101 rule stays unexempted here
        raise AssertionError(f"{actual!r} != {expected!r}")


def test_prompt_texts_equal_master_by_sha256() -> None:
    values = {
        "FIRST_LOOK_NOTE": FIRST_LOOK_NOTE,
        "ASSUMED_NOTE": ASSUMED_NOTE,
        "TAXMIN": TAXMIN,
        "ASSUME_DIRECTIVE": ASSUME_DIRECTIVE,
        "SITUATION_SYSTEM": SITUATION_SYSTEM,
    }
    for name, value in values.items():
        _expect(hashlib.sha256(value.encode("utf-8")).hexdigest(), EXPECTED_SHA[name])


def test_prompts_root_is_the_service_root() -> None:
    _expect(prompts.ROOT, service.ROOT)
    text = (service.ROOT / "prompts" / "solve.md").read_text(encoding="utf-8")
    _expect(prompts.prompt("solve"), text)


def test_moved_files_find_the_same_folders() -> None:
    _expect(product.ROOT, service.ROOT)
    _expect(i18n.LOCALES, service.ROOT / "locales")
    _expect((service.ROOT / "pyproject.toml").is_file(), True)


def test_figure_mark_format_equals_the_old_percent_format() -> None:
    for k in (0, 1, 9, 10, 123, -1, 2**31, -(10**12)):
        _expect(f"{{{{figure {k}}}}}", str.__mod__("{{figure %d}}", k))


def test_small_talk_is_the_old_split_result() -> None:
    _expect(smalltalk.SMALL_TALK, frozenset(OLD_SMALL_TALK.split()))


def test_word_pattern_finds_the_same_words_as_before() -> None:
    old = re.compile(OLD_WORD_PATTERN)
    samples = ["salom\u02bbaka", "bo\u2019ldi", "ko\u02bbp", "rahmat, aka!", "\u0440\u0430\u0445"]
    for sample in samples:
        _expect(smalltalk.WORD.findall(sample), old.findall(sample))
