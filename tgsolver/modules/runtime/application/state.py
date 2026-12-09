"""The attributes the Service mixins read from each other.

Annotations only: a class body with no values creates no attribute at run time, so the mixins and
Service see the same instance attributes as before.
"""

from collections.abc import Callable
from typing import Any


class ServiceState:
    FORBIDDEN: Any
    access_checked: Any
    cfg: Any
    data: Any
    deleted: Any
    group_rules: Any
    last_fallbacks: Any
    last_send: Any
    locked_call: Callable[..., Any]
    me: Any
    owners: Any
    process: Callable[..., Any]
    render_lock: Any
    rt: Any
    store: Any
    tg: Any
    tg_lock: Any
    timeout: Callable[..., Any]
