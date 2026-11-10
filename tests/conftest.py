"""Shared test setup.

The service reads chats event-driven since 2026-11-10 (tgsolver/watch.py). The fake Telegram servers of
the older tests answer every tool, wait_for_events included, with a send result, so those tests keep
polling every chat as they were written for; event mode is tested in tests/test_watch.py. A test that
wants event mode marks itself with @pytest.mark.events.
"""
import pytest

from tgsolver import service


def pytest_configure(config):
    config.addinivalue_line("markers", "events: run the service in event mode (wait_for_events)")


@pytest.fixture(autouse=True)
def _poll_every_chat(request, monkeypatch):
    if request.node.get_closest_marker("events"):
        return
    monkeypatch.setattr(service.Service, "events_on", lambda self: False)
