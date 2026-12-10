"""The attributes the Service mixins read from each other.

Annotations only: a class body with no values creates no attribute at run time, so the mixins and
Service see the same instance attributes as before.
"""

from collections.abc import Callable
from typing import Any, Protocol


class ServiceState:
    UNSOLVED: Any
    _draw: Callable[..., Any]
    _tl: Any
    add_situation: Callable[..., Any]
    ask: Callable[..., Any]
    ask_person: Callable[..., Any]
    assume_and_state: Callable[..., Any]
    chat_text: Callable[..., Any]
    confirm: Any
    counter_lock: Any
    counters: Any
    counters_line: Callable[..., Any]
    dm_copy: Any
    download: Any
    draft: Any
    draw: Callable[..., Any]
    fmt: Any
    group_task_context: Callable[..., Any]
    guards: Callable[..., Any]
    is_me: Any
    lang: Any
    listed: Callable[..., Any]
    posted_since: Callable[..., Any]
    language: Callable[..., Any]
    monitor: Any
    post: Any
    pre_get: Any
    pre_key: Any
    redraw: Callable[..., Any]
    retry_status: Any
    rules: Any
    send: Any
    send_answer: Any
    send_files: Any
    unsolved_note: Callable[..., Any]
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
    attempts: Any
    llm: Any
    retry: RetryPort
    stats_port: StatsPort
    mirror_port: MirrorPort
    survival_port: SurvivalPort
    backlog: Any
    command: Callable[..., Any]
    count: Callable[..., Any]
    dms: DMPort
    control_port: ControlPort
    fetch: Callable[..., Any]
    futures: Any
    inflight: Any
    pool: Any
    pre: Any
    pre_lock: Any
    pre_pool: Any
    pre_started: Any
    reacting: Any
    reactions: Any
    report_failure: Callable[..., Any]
    sched_lock: Any
    watch: Any
    workers: Any


class RetryPort(Protocol):
    """The retry queue as the scheduler uses it; the service supplies the SQL implementation."""

    def open_db(self, path: Any) -> Any: ...
    def record_failure(self, db: Any, key: Any, error: Any, now: Any) -> Any: ...
    def due(self, db: Any, now: Any) -> Any: ...
    def mark_done(self, db: Any, key: Any) -> Any: ...
    def status_of(self, db: Any, key: Any) -> Any: ...
    def attempts_of(self, db: Any, chat: Any, last_id: Any) -> Any: ...
    def summary_for_stale(self, db: Any, now: Any) -> Any: ...


class StatsPort(Protocol):
    """Owner statistics: queries and the picture; the service supplies the SQL implementation."""

    def compute(self, *args: Any, **kwargs: Any) -> Any: ...
    def render(self, *args: Any, **kwargs: Any) -> Any: ...


class MirrorPort(Protocol):
    """The mirror list of the owner's commands; the service supplies the implementation."""

    def add_user(self, *args: Any, **kwargs: Any) -> Any: ...
    def remove_user(self, *args: Any, **kwargs: Any) -> Any: ...
    def describe(self, *args: Any, **kwargs: Any) -> Any: ...


class SurvivalPort(Protocol):
    """Message survival checks of the scheduler; the service supplies the SQL implementation."""

    def due(self, *args: Any, **kwargs: Any) -> Any: ...
    def record(self, *args: Any, **kwargs: Any) -> Any: ...


class DMPort(Protocol):
    """Private chats the service may read; the service supplies the DMWatch implementation."""

    active: Any

    def scan(self, *args: Any, **kwargs: Any) -> Any: ...
    def since(self, *args: Any, **kwargs: Any) -> Any: ...
    def owner_busy(self, *args: Any, **kwargs: Any) -> Any: ...
    def must_wait(self) -> bool: ...
    def is_contact(self, chat: Any) -> bool: ...


class ControlPort(Protocol):
    """The owner's control functions that touch Telegram or the state; the service supplies them."""

    def handle_me(self, *args: Any, **kwargs: Any) -> Any: ...
    def parse_message_link(self, *args: Any, **kwargs: Any) -> Any: ...
