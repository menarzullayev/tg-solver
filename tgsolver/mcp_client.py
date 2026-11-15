"""Minimal MCP stdio client for the shared Telegram server (mcp_share.py shim)."""
import json
import re
import queue
import subprocess
import sys
import threading
from pathlib import Path

SENDER_ID_MARK = re.compile(r"\[id=-?\d+\]")


def legacy_senders(payload):
    """Write every message's sender the way the older chigwell/telegram-mcp did: "Name (@user) [id=123]".

    Upstream (2026-11) puts only the name in "sender" and the id and username in "sender_id" and
    "username". The service reads ids, bot accounts ("(@...bot)") and its own messages from that one
    string, so the newer shape is folded back here, once, for every tool that returns messages.
    Messages already in the old shape are left alone."""
    if not isinstance(payload, dict):
        return payload
    rows = payload.get("results")
    if isinstance(rows, list):
        for m in rows:
            if not isinstance(m, dict) or m.get("sender_id") is None:
                continue
            sender = str(m.get("sender") or "")
            if SENDER_ID_MARK.search(sender):
                continue
            user = m.get("username")
            if user and f"(@{user})" not in sender:
                sender += f" (@{user})"
            m["sender"] = f"{sender} [id={m['sender_id']}]".strip()
    return payload

SHIM = Path.home() / ".mcp-registry" / "mcp_share.py"


class McpError(RuntimeError):
    pass


class McpClient:
    def __init__(self, server: str, command=None):
        """server: an MCP server name, or "name#session" for a multi-account server (telegram-userbot-pro):
        every call then carries that `session`, so one shared server serves each account separately."""
        self.server = server
        name, _, session = server.partition("#")
        self.session = session or None
        self.command = command or [sys.executable, str(SHIM), name]
        self.proc = None
        self._id = 0
        self._inbox: queue.Queue = queue.Queue()

    def start(self):
        # A fresh queue per connection: the reader of a connection that was closed still puts its
        # end-of-stream marker on its own queue, and must not end the new connection with it.
        self._inbox = queue.Queue()
        self.proc = subprocess.Popen(
            self.command,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        threading.Thread(target=self._reader, args=(self.proc, self._inbox), daemon=True).start()
        self._request("initialize", {
            "protocolVersion": "2024-11-05", "capabilities": {},
            "clientInfo": {"name": "tg-solver", "version": "0.1"},
        }, timeout=60)
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def close(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
        self.proc = None

    @staticmethod
    def _reader(proc, inbox):
        for line in proc.stdout:
            line = line.strip()
            if line:
                try:
                    inbox.put(json.loads(line))
                except json.JSONDecodeError:
                    pass
        inbox.put(None)

    def _send(self, obj):
        try:
            self.proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()
        except (OSError, AttributeError) as e:
            raise McpError(f"connection lost: {e}") from e

    def _request(self, method, params, timeout):
        self._id += 1
        rid = self._id
        self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        while True:
            try:
                msg = self._inbox.get(timeout=timeout)
            except queue.Empty:
                raise McpError(f"timeout waiting for {method}") from None
            if msg is None:
                raise McpError("server closed the connection")
            if msg.get("id") != rid:
                continue
            if "error" in msg:
                raise McpError(str(msg["error"]))
            return msg.get("result", {})

    def call(self, tool: str, args: dict, timeout: float = 120):
        """Call a tool; return its text payload parsed as JSON when possible."""
        if self.proc is None or self.proc.poll() is not None:
            self.start()
        if self.session and "session" not in args:
            args = {**args, "session": self.session}
        res = self._request("tools/call", {"name": tool, "arguments": args}, timeout)
        text = "\n".join(c.get("text", "") for c in res.get("content", []) if c.get("type") == "text")
        if res.get("isError"):
            raise McpError(f"{tool}: {text[:500]}")
        try:
            return legacy_senders(json.loads(text))
        except json.JSONDecodeError:
            return text
