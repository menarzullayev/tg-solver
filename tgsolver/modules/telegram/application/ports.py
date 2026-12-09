"""What the command code may call on the Telegram side: signatures only."""

from typing import Any

from tgsolver.modules.runtime.application.state import ServiceState
from tgsolver.modules.telegram.domain.mcp_protocol import McpError


class NoMediaError(McpError):
    """The message has no downloadable media."""


class OutboxPort(ServiceState):
    """The output methods the command code calls."""

    def send(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError

    def send_answer(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError

    def post(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError

    def download(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError

    def is_me(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError

    def draft(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError


class UnrenderedPagesError(Exception):
    """A pages-only answer whose handwritten pages would show raw LaTeX."""
