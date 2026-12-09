"""Service resolves each OutboxPort method to the real implementation, not the stub."""

from tgsolver import service
from tgsolver.modules.telegram.application.ports import OutboxPort


def _expect(actual: object, expected: object) -> None:
    if actual != expected:  # explicit raise, not assert: the S101 rule stays unexempted here
        raise AssertionError(f"{actual!r} != {expected!r}")


def test_every_port_method_resolves_past_the_port() -> None:
    names = [n for n, v in vars(OutboxPort).items() if callable(v) and not n.startswith("__")]
    _expect(sorted(names), ["download", "draft", "is_me", "post", "send", "send_answer"])
    for name in names:
        owner = next(c for c in service.Service.__mro__ if name in vars(c))
        if owner is OutboxPort:
            raise AssertionError(f"{name} resolves to the port's stub")
