"""The renamed exceptions still classify as content: retry matches type(e).__name__ (0007 PR B)."""

from tgsolver.modules.storage.domain import retry_policy
from tgsolver.service import NoMediaError, UnrenderedPagesError


def _expect(actual: object, expected: object) -> None:
    if actual != expected:  # explicit raise, not assert: the S101 rule stays unexempted here
        raise AssertionError(f"{actual!r} != {expected!r}")


def test_no_media_error_with_its_message_is_content() -> None:
    _expect(
        retry_policy.classify_error(NoMediaError("download of @g/5 produced no file")),
        retry_policy.CONTENT,
    )


def test_unrendered_pages_error_with_its_message_is_content() -> None:
    exc = UnrenderedPagesError("formula drawn as plain text: $x^2$")
    _expect(retry_policy.classify_error(exc), retry_policy.CONTENT)
