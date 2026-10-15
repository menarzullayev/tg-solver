import sys
import textwrap
import time
import unittest

from tgsolver.mcp_client import McpClient, McpError

# A stand-in MCP server: answers initialize and one tool, then hangs on "slow" (like a stuck
# Telegram call) or exits on "die".
FAKE = textwrap.dedent('''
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
        else:
            out = {"content": [{"type": "text", "text": json.dumps({"ok": True})}]}
        print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": out}), flush=True)
''')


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
        time.sleep(0.5)                      # the old reader has put its end marker by now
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


if __name__ == "__main__":
    unittest.main()
