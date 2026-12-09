"""Owner decision of 2026-11-10: read only the chats that had a new message (wait_for_events), poll as
before when the server has no event tools, and fold the newer sender fields back into one string."""

import unittest

from tgsolver import service
from tgsolver.modules.telegram.domain.messages import BOT_SENDER
from tgsolver.modules.telegram.domain.mcp_protocol import McpError, legacy_senders
from tgsolver.modules.telegram.infrastructure.watch import Watcher

ME = 1808327630
IDS = {"grpA": -1001, "grpB": -1002}


class FakeServer:
    def __init__(self):
        self.calls, self.events, self.answer, self.raise_ = [], [], None, None

    def __call__(self, tool, args, timeout=120):
        self.calls.append((tool, dict(args)))
        if tool == "get_chat":
            return {"id": IDS[args["chat_id"]]}
        if self.raise_:
            raise self.raise_
        if self.answer is not None:
            return self.answer
        if args.get("after_seq") == -1:
            return {"boot": "b1", "gap": False, "last_seq": 10, "events": []}
        ev, self.events = self.events, []
        return {"boot": "b1", "gap": False, "last_seq": 10 + len(ev), "events": ev}


class WatcherTest(unittest.TestCase):
    def setUp(self):
        self.srv, self.t, self.slept = FakeServer(), [0.0], []
        self.w = Watcher(
            self.srv,
            wait_seconds=15,
            full_sweep_seconds=300,
            clock=lambda: self.t[0],
            sleep=self.slept.append,
        )
        self.chats = ["grpA", "grpB", "me", "555"]

    def test_first_cycle_reads_every_chat_and_starts_from_now(self):
        self.assertEqual(self.w.due(self.chats, ME), self.chats)
        self.assertEqual(
            self.srv.calls[0], ("wait_for_events", {"after_seq": -1, "timeout": 0, "limit": 1})
        )
        self.assertEqual((self.w.boot, self.w.seq), ("b1", 10))

    def test_only_chats_with_an_event_are_read(self):
        self.w.due(self.chats, ME)
        self.srv.events = [{"chat_id": -1002, "message_id": 7}, {"chat_id": ME, "message_id": 9}]
        self.assertEqual(self.w.due(self.chats, ME), ["grpB", "me"])
        tool, args = [c for c in self.srv.calls if c[0] == "wait_for_events"][-1]
        self.assertEqual((args["after_seq"], args["boot"], args["timeout"]), (10, "b1", 15))
        self.assertEqual(self.w.seq, 12)

    def test_a_private_chat_is_matched_by_its_numeric_id(self):
        self.w.due(self.chats, ME)
        self.srv.events = [{"chat_id": 555}]
        self.assertEqual(self.w.due(self.chats, ME), ["555"])

    def test_no_event_no_read(self):
        self.w.due(self.chats, ME)
        self.assertEqual(self.w.due(self.chats, ME), [])
        self.assertEqual(self.slept, [])  # the long-poll itself was the pause

    def test_a_restart_or_a_gap_reads_every_chat(self):
        self.w.due(self.chats, ME)
        for answer in (
            {"boot": "b2", "reset": True, "gap": True, "last_seq": 0, "events": []},
            {"boot": "b1", "gap": True, "last_seq": 40, "events": []},
        ):
            self.srv.answer = answer
            self.assertEqual(self.w.due(self.chats, ME), self.chats)
        self.assertEqual(self.w.seq, 40)

    def test_full_sweep_every_five_minutes(self):
        self.w.due(self.chats, ME)
        self.t[0] = 299
        self.assertEqual(self.w.due(self.chats, ME), [])
        self.t[0] = 301
        self.assertEqual(self.w.due(self.chats, ME), self.chats)

    def test_an_older_server_without_event_tools_is_polled(self):
        self.srv.raise_ = McpError("wait_for_events: Unknown tool: wait_for_events")
        self.assertEqual(self.w.due(self.chats, ME), self.chats)
        self.assertFalse(self.w.enabled)
        self.assertEqual(self.w.due(self.chats, ME), self.chats)

    def test_an_error_pauses_instead_of_spinning(self):
        self.w.due(self.chats, ME)
        self.srv.raise_ = McpError("connection lost")
        self.assertEqual(self.w.due(self.chats, ME), self.chats)
        self.assertEqual(self.slept, [15])
        self.assertTrue(self.w.enabled)
        self.srv.raise_, self.srv.answer = None, "An error occurred (code: GEN-ERR-123)."
        self.assertEqual(self.w.due(self.chats, ME), self.chats)
        self.assertEqual(self.slept, [15, 15])


class LegacySenderTest(unittest.TestCase):
    def test_new_fields_are_folded_into_the_old_string(self):
        res = legacy_senders(
            {
                "results": [
                    {
                        "id": 1,
                        "sender": "zkrv fx",
                        "sender_id": 9215594931,
                        "username": "zokirovtrd",
                    },
                    {
                        "id": 2,
                        "sender": "Lols Anti Spam",
                        "sender_id": 5367866773,
                        "username": "LolsBot",
                    },
                    {"id": 3, "sender": "Ali (@ali) [id=7]", "sender_id": 7, "username": "ali"},
                    {"id": 4, "sender": "Old", "media": "photo"},
                ]
            }
        )["results"]
        self.assertEqual(
            [m["sender"] for m in res],
            [
                "zkrv fx (@zokirovtrd) [id=9215594931]",
                "Lols Anti Spam (@LolsBot) [id=5367866773]",
                "Ali (@ali) [id=7]",
                "Old",
            ],
        )

    def test_the_service_reads_ids_and_bots_from_the_folded_string(self):
        new = {"sender": "Lols Anti Spam", "sender_id": 5367866773, "username": "LolsBot"}
        self.assertIsNone(BOT_SENDER.search(new["sender"]))  # unfolded: a bot looks human
        folded = legacy_senders({"results": [dict(new)]})["results"][0]
        self.assertIsNotNone(BOT_SENDER.search(folded["sender"]))
        self.assertEqual(service.sender_of(folded)[0], 5367866773)

    def test_payloads_without_messages_pass_through(self):
        self.assertEqual(legacy_senders("text"), "text")
        self.assertEqual(legacy_senders({"id": 5}), {"id": 5})


if __name__ == "__main__":
    unittest.main()


import pytest  # noqa: E402


@pytest.mark.events
def test_the_service_reads_only_the_chats_that_had_an_event(tmp_path):
    import json
    from pathlib import Path
    from datetime import datetime, timezone

    cfg = json.loads(
        (Path(__file__).resolve().parent.parent / "config.json").read_text(encoding="utf-8")
    )
    cfg.update(
        data_dir=str(tmp_path), chats=["grpA", "grpB"], live=True, mirror=[], watch_dms=False
    )
    svc = service.Service(cfg)
    read = []

    class Tg:
        def call(self, tool, args, timeout=120):
            if tool == "wait_for_events":
                if args.get("after_seq") == -1:
                    return {"boot": "b", "gap": False, "last_seq": 5, "events": []}
                return {
                    "boot": "b",
                    "gap": False,
                    "last_seq": 6,
                    "events": [{"chat_id": -1002, "message_id": 3}],
                }
            if tool == "get_chat":
                return {"id": IDS[args["chat_id"]]}
            if tool == "list_messages":
                read.append(args["chat_id"])
                return {
                    "results": [
                        {
                            "id": 3,
                            "sender": "A",
                            "sender_id": 42,
                            "date": datetime.now(timezone.utc).isoformat(),
                            "text": "salom",
                        }
                    ]
                }
            return {}

        def close(self):
            pass

    svc.tg = Tg()
    svc.rt.chats = {"grpA": {"live": True}, "grpB": {"live": True}}
    svc.poll()  # first cycle: every chat
    assert sorted(read) == sorted(["grpA", "grpB", svc.me])
    read.clear()
    svc.poll()  # then only the chat with an event
    assert read == ["grpB"]
    svc.store.db.close()
