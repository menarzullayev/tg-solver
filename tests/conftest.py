"""Shared test setup.

The service reads chats event-driven since 2026-11-10 (tgsolver/watch.py). The fake Telegram servers of
the older tests answer every tool, wait_for_events included, with a send result, so those tests keep
polling every chat as they were written for; event mode is tested in tests/test_watch.py. A test that
wants event mode marks itself with @pytest.mark.events.
"""

import os
import subprocess
from pathlib import Path

import pytest
from hypothesis import HealthCheck, settings

from tgsolver import service
from tgsolver.modules.drawing.infrastructure import handwrite
from tgsolver.modules.telegram.domain import group_rules as grouprules

# 0008.83: property tests run the same way on every machine (deterministic, bounded)
settings.register_profile(
    "ci",
    max_examples=50,
    deadline=None,
    derandomize=True,
    suppress_health_check=[HealthCheck.too_slow],
)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "ci"))


def pytest_configure(config):
    config.addinivalue_line("markers", "events: run the service in event mode (wait_for_events)")


@pytest.fixture(autouse=True)
def _handwrite_flags():
    """Service() sets module flags of handwrite from its config (style, spread, date); they must not leak into the
    next test."""
    names = ("STYLE", "SPREAD", "SHOW_DATE", "FOOTER_NOTE", "SIGNATURE")
    saved = {n: getattr(handwrite, n) for n in names}
    yield
    for n, v in saved.items():
        setattr(handwrite, n, v)


@pytest.fixture(autouse=True)
def _poll_every_chat(request, monkeypatch):
    if request.node.get_closest_marker("events"):
        return
    monkeypatch.setattr(service.Service, "events_on", lambda self: False)


@pytest.fixture(autouse=True)
def _no_group_rules(request, monkeypatch):
    """The older fake Telegram servers know nothing of raw_call: groups have no limits except in test_group_rules."""
    if request.node.path.name != "test_group_rules.py":
        monkeypatch.setattr(grouprules.GroupRules, "get", lambda self, chat: grouprules.NO_LIMITS)


# The guard tests read the repo's config.json as their base settings. The owner edits that file in the working tree
# (drafts_chat, groups, ...) without committing, which broke them. They now get the COMMITTED version
# (`git show HEAD:config.json`); with no git, the file on disk.
_ROOT = Path(__file__).resolve().parent.parent
_CONFIG = (_ROOT / "config.json").resolve()


def _committed_config():
    try:
        out = subprocess.run(
            ["git", "-C", str(_ROOT), "show", "HEAD:config.json"], capture_output=True, timeout=20
        )
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.decode("utf-8")
    except OSError, subprocess.SubprocessError:
        pass
    return None


_COMMITTED = _committed_config()


@pytest.fixture(autouse=True)
def _committed_config_defaults(monkeypatch):
    if _COMMITTED is None:
        return
    real = Path.read_text

    def read_text(self, *args, **kw):
        try:
            if self.resolve() == _CONFIG:
                return _COMMITTED
        except OSError:
            pass
        return real(self, *args, **kw)

    monkeypatch.setattr(Path, "read_text", read_text)
