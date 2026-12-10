"""Characterization of the seven Service methods no test reached before PR C (0007 L3 PR C).

The assertions fix today's behaviour: the wait next_wake returns, which pre-triage is started and
when, what stale_summary and check_survival tell the owner, what ask_person accepts, what redraw
returns when nothing is rejected, and which calls poll makes. Time is a fake clock (time_machine).
"""

import datetime as dt
from typing import ClassVar
from unittest import mock

import pytest
import time_machine
from wiring import GROUP, Base

from tgsolver.modules.storage.domain import survival_policy
from tgsolver.modules.storage.infrastructure import retry, survival
from tgsolver.modules.telegram.domain.mcp_protocol import McpError
from tgsolver.modules.telegram.infrastructure import outbox

NOW = dt.datetime(2026, 12, 9, 12, 0, 0, tzinfo=dt.UTC)


def _expect(actual: object, expected: object) -> None:
    if actual != expected:  # explicit raise, not assert: the S101 rule stays unexempted here
        raise AssertionError(f"{actual!r} != {expected!r}")


FAILED = "An error occurred (code: MSG-ERR-617)."


class NextWakeTest(Base):
    cfg_over: ClassVar[dict] = {"settle_seconds": 8, "pretriage_delay": 4, "pretriage": True}

    def test_nothing_pending_means_no_wait(self) -> None:
        with time_machine.travel(NOW, tick=False):
            _expect(self.svc.next_wake(), None)

    def test_a_settling_batch_wakes_at_its_pretriage_time(self) -> None:
        with time_machine.travel(NOW, tick=False):
            self.add(11, age_seconds=1)  # quiet for 1 s: pretriage at 4 s, settle at 8 s
            wait = self.svc.next_wake()
        # the earlier of the two waits, plus the 0.2 s margin: pretriage is due in 3 s
        _expect(round(wait, 1), 3.2)


class SchedulePretriageTest(Base):
    cfg_over: ClassVar[dict] = {"settle_seconds": 8, "pretriage_delay": 4, "pretriage": True}

    def test_a_quiet_request_starts_one_look_and_not_twice(self) -> None:
        started = []
        with mock.patch.object(
            self.svc, "_pretriage", side_effect=lambda g: started.append(len(g))
        ):
            with time_machine.travel(NOW, tick=False):
                self.add(11, age_seconds=5)  # quiet 5 s: past pretriage_delay, before settle
                self.svc.schedule_pretriage()
                self.svc.schedule_pretriage()  # same message set: no second look
            self.svc.pre_pool.shutdown(wait=True)
        _expect(started, [1])

    def test_paused_starts_nothing(self) -> None:
        started = []
        self.svc.rt.paused = True
        with (
            mock.patch.object(self.svc, "_pretriage", side_effect=lambda g: started.append(1)),
            time_machine.travel(NOW, tick=False),
        ):
            self.add(11, age_seconds=5)
            self.svc.schedule_pretriage()
        _expect(started, [])


class StaleSummaryTest(Base):
    def test_a_summary_is_sent_to_me_and_returned(self) -> None:
        with mock.patch.object(retry, "summary_for_stale", return_value="3 zaxira so'rovi"):
            text = self.svc.stale_summary(now=1000.0)
        _expect(text, "3 zaxira so'rovi")
        sent = [args for tool, args in self.tg.calls if tool == "send_rich_message"]
        _expect(any(a["chat_id"] == self.svc.me and a["text"] == text for a in sent), True)

    def test_no_text_means_nothing_is_sent(self) -> None:
        before = len(self.tg.calls)
        with mock.patch.object(retry, "summary_for_stale", return_value=""):
            _expect(self.svc.stale_summary(now=1000.0), "")
        _expect(len(self.tg.calls), before)


class CheckSurvivalTest(Base):
    cfg_over: ClassVar[dict] = {"survival_check": [GROUP]}

    def test_a_removed_answer_is_reported_to_me(self) -> None:
        self.svc.rt.chats[GROUP] = {"live": True, "added": 0}
        with (
            mock.patch.object(survival, "due", return_value=[(GROUP, 5)]),
            mock.patch.object(survival_policy, "gone", return_value=True),
            mock.patch.object(survival, "record", return_value=False),
        ):
            self.svc.check_survival(now=1000.0)
        notes = [a["text"] for tool, a in self.tg.calls if tool == "send_rich_message"]
        _expect(any("o'chirildi" in n for n in notes), True)
        _expect(
            self.svc.rt.chats[GROUP]["live"], True
        )  # the first removal does not switch the chat off

    def test_a_second_removal_switches_the_chat_to_drafts(self) -> None:
        self.svc.rt.chats[GROUP] = {"live": True, "added": 0}
        with (
            mock.patch.object(survival, "due", return_value=[(GROUP, 5)]),
            mock.patch.object(survival_policy, "gone", return_value=True),
            mock.patch.object(survival, "record", return_value=True),
        ):
            self.svc.check_survival(now=1000.0)
        _expect(self.svc.rt.chats[GROUP]["live"], False)


class SurvivalUnknownTest(CheckSurvivalTest):
    def test_a_failed_look_is_repeated_and_changes_nothing(self) -> None:
        self.svc.rt.chats[GROUP] = {"live": True, "added": 0}
        lost = {"ok": False, "error": {"code": "CONNECTIONERROR", "message": "lost"}}
        with (
            mock.patch.object(survival, "due", return_value=[(GROUP, 5)]),
            mock.patch.object(survival, "record", return_value=True) as record,
            mock.patch.object(self.tg, "call", return_value=lost) as call,
        ):
            self.svc.check_survival(now=1000.0)
        _expect(record.call_count, 0)
        _expect([c.args[0] for c in call.call_args_list], ["get_messages"])  # no notice
        _expect(self.svc.rt.chats[GROUP]["live"], True)


class AskPersonTest(Base):
    def test_a_posted_question_is_recorded_as_sent(self) -> None:
        mine = {"id": 77, "sender": f"Me [id={self.svc.cfg['my_user_id']}]"}
        listings = iter([{"results": []}, {"results": [mine]}])
        with (
            mock.patch.object(
                self.tg, "call", side_effect=lambda tool, args, timeout=120: next(listings)
            ),
            mock.patch.object(self.svc, "post", return_value="Replied to message 9 in chat G."),
        ):
            self.svc.ask_person(GROUP, 9, [9], "Savol?")
        _expect(self.svc.store.sent(GROUP, 77, "question") != [], True)

    def test_a_failed_post_raises(self) -> None:
        with (
            mock.patch.object(self.tg, "call", return_value={"results": []}),
            mock.patch.object(self.svc, "post", return_value="error: flood wait"),
            pytest.raises(McpError, match="question not sent"),
        ):
            self.svc.ask_person(GROUP, 9, [9], "Savol?")


class AskPersonReadBackTest(Base):
    """The question is out; only its id is missing."""

    def ask(self, *listings: object) -> None:
        answers = iter(listings)
        with (
            mock.patch.object(outbox, "READ_BACK_WAITS", (0, 0, 0)),
            mock.patch.object(
                self.tg, "call", side_effect=lambda tool, args, timeout=120: next(answers)
            ),
            mock.patch.object(
                self.svc, "post", return_value="Replied to message 9 in chat G."
            ) as self.post,
        ):
            self.svc.ask_person(GROUP, 9, [9], "Savol?")

    def test_a_failed_reading_after_the_post_is_tried_again(self) -> None:
        mine = {"id": 77, "sender": f"Me [id={self.svc.cfg['my_user_id']}]"}
        self.ask({"results": []}, FAILED, {"results": [mine]})
        _expect(self.svc.store.sent(GROUP, 77, "question") != [], True)

    def test_a_question_whose_id_stays_unknown_is_no_error(self) -> None:
        self.ask({"results": []}, FAILED, FAILED, FAILED)  # an error would ask a second time
        _expect(self.post.call_count, 1)

    def test_a_failed_reading_before_the_post_posts_nothing(self) -> None:
        with pytest.raises(McpError, match="not read"):
            self.ask(FAILED)
        _expect(self.post.call_count, 0)

    def test_a_chat_without_messages_can_be_asked(self) -> None:
        mine = {"id": 77, "sender": f"Me [id={self.svc.cfg['my_user_id']}]"}
        self.ask("No messages found matching the criteria.", {"results": [mine]})
        _expect(self.svc.store.sent(GROUP, 77, "question") != [], True)


class RedrawTest(Base):
    def test_nothing_rejected_returns_no_drawings(self) -> None:
        got = self.svc.redraw(GROUP, 9, [9], None, "m", {"figures": []}, [1], "", None)
        _expect(got, {})

    def test_a_rejected_number_outside_the_figures_returns_no_drawings(self) -> None:
        solved = {"figures": [{"needed": True}], "problem_statement": "x"}
        got = self.svc.redraw(GROUP, 9, [9], None, "m", solved, [2], "", None)
        _expect(got, {})


class PollTest(Base):
    def test_each_watched_chat_is_read_with_the_first_window(self) -> None:
        self.svc.rt.chats[GROUP] = {"live": True, "added": 0}
        with time_machine.travel(NOW, tick=False):
            self.svc.poll()
        reads = [args for tool, args in self.tg.calls if tool == "list_messages"]
        _expect({"chat_id": GROUP, "limit": 50} in reads, True)
