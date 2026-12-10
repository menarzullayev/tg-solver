import sys
import textwrap
import time
import unittest

from tgsolver.modules.telegram.domain.mcp_protocol import McpError
from tgsolver.modules.telegram.infrastructure.mcp_client import McpClient

# A stand-in MCP server: answers initialize and one tool, then hangs on "slow" (like a stuck
# Telegram call) or exits on "die".
FAKE = textwrap.dedent("""
    import json, sys, time
    for line in sys.stdin:
        msg = json.loads(line)
        if "id" not in msg:
            continue
        if msg["method"] == "initialize":
            out = {"protocolVersion": "2024-11-05"}
        elif msg["params"]["name"] == "slow":
            time.sleep(30); continue
        elif msg["params"]["name"] == "die":
            sys.exit(0)
        elif msg["params"]["name"] == "text_error":
            out = {"content": [{"type": "text", "text": "Error: not connected"}]}
        elif msg["params"]["name"] == "echo":
            out = {"content": [{"type": "text", "text": json.dumps(msg["params"]["arguments"])}]}
        else:
            out = {"content": [{"type": "text", "text": json.dumps({"ok": True})}]}
        print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": out}), flush=True)
""")


class ReconnectTest(unittest.TestCase):
    def client(self):
        c = McpClient("fake", command=[sys.executable, "-c", FAKE])
        self.addCleanup(c.close)
        return c

    def test_reconnect_after_the_server_died(self):
        c = self.client()
        self.assertEqual(c.call("ping", {}), {"ok": True})
        with self.assertRaises(McpError):
            c.call("die", {}, timeout=10)
        c.close()
        time.sleep(0.5)  # the old reader has put its end marker by now
        self.assertEqual(c.call("ping", {}), {"ok": True})
        self.assertEqual(c.call("ping", {}), {"ok": True})

    def test_reconnect_after_a_timed_out_call(self):
        # what happened on 2026-10-15: a call timed out, the connection was closed, and every
        # new connection failed at once with "server closed the connection"
        c = self.client()
        with self.assertRaises(McpError):
            c.call("slow", {}, timeout=1)
        c.close()
        time.sleep(0.5)
        for _ in range(3):
            self.assertEqual(c.call("ping", {}), {"ok": True})

    def test_only_a_call_that_worked_sets_the_time_readiness_reads(self):
        c = self.client()
        self.assertIsNone(c.last_ok)
        self.assertEqual(c.call("text_error", {}), "Error: not connected")
        self.assertIsNone(c.last_ok)
        c.call("ping", {})
        self.assertAlmostEqual(c.last_ok, time.time(), delta=30)


class SessionTest(unittest.TestCase):
    """telegram-userbot-pro serves several accounts; "server#session" picks one for every call."""

    def test_server_name_and_session_are_split(self):
        c = McpClient("telegram-userbot-pro#narzullayevs")
        self.assertEqual(c.session, "narzullayevs")
        self.assertEqual(c.command[-1], "telegram-userbot-pro")
        plain = McpClient("telegram-chigwell-menarzullayev")
        self.assertIsNone(plain.session)
        self.assertEqual(plain.command[-1], "telegram-chigwell-menarzullayev")

    def test_every_call_carries_the_session(self):
        c = McpClient("x#acc", command=[sys.executable, "-c", FAKE])
        self.addCleanup(c.close)
        self.assertEqual(c.call("echo", {"chat_id": 1}), {"chat_id": 1, "session": "acc"})
        self.assertEqual(
            c.call("echo", {"session": "other"}), {"session": "other"}
        )  # an explicit one wins

    def test_no_session_adds_nothing(self):
        c = McpClient("x", command=[sys.executable, "-c", FAKE])
        self.addCleanup(c.close)
        self.assertEqual(c.call("echo", {"chat_id": 1}), {"chat_id": 1})


if __name__ == "__main__":
    unittest.main()
