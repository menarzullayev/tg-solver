"""Minimal MCP stdio client for the shared Telegram server (mcp_share.py shim)."""

import json
import queue
import re
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

SENDER_ID_MARK = re.compile(r"\[id=-?\d+\]")


def legacy_senders(payload: Any) -> Any:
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


class _Conn:
    """One server process and the callers waiting on it, keyed by request id."""

    def __init__(self, proc: Any) -> None:
        self.proc = proc
        self.waiters: dict[Any, Any] = {}
        self.closed = False
        self.lock = threading.Lock()  # waiters, closed
        self.write_lock = threading.Lock()  # one request line at a time on stdin


class McpClient:
    """Thread-safe (DECISION-006 T6): several worker threads may call() at once over the one server process.
    Each request has its own reply queue, so a reply is never taken by (or lost to) another caller."""

    def __init__(self, server: str, command: Any = None) -> None:
        """server: an MCP server name, or "name#session" for a multi-account server (telegram-userbot-pro):
        every call then carries that `session`, so one shared server serves each account separately."""
        self.server = server
        name, _, session = server.partition("#")
        self.session = session or None
        self.command = command or [sys.executable, str(SHIM), name]
        self.proc: Any = None
        self._conn: Any = None
        self._id = 0
        self._id_lock = threading.Lock()
        self._conn_lock = threading.RLock()

    def start(self) -> None:
        # A fresh connection object per start: the reader of a connection that was closed still wakes
        # its own waiters at end-of-stream, and must not end the new connection with it.
        with self._conn_lock:
            proc = subprocess.Popen(
                self.command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                bufsize=1,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            conn = _Conn(proc)
            self.proc, self._conn = proc, conn
            threading.Thread(target=self._reader, args=(conn,), daemon=True).start()
            self._request(
                conn,
                "initialize",
                {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "tg-solver", "version": "0.1"},
                },
                timeout=60,
            )
            self._send(conn, {"jsonrpc": "2.0", "method": "notifications/initialized"})

    def close(self) -> Any:
        with self._conn_lock:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
            self.proc = None

    @staticmethod
    def _reader(conn: Any) -> Any:
        for line in conn.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            with conn.lock:
                q = conn.waiters.get(msg.get("id")) if isinstance(msg, dict) else None
            if q is not None:
                q.put(msg)
        with conn.lock:  # end of stream: wake everyone, refuse new waiters
            conn.closed = True
            waiting = list(conn.waiters.values())
        for q in waiting:
            q.put(None)

    @staticmethod
    def _send(conn: Any, obj: Any) -> Any:
        try:
            with conn.write_lock:
                conn.proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
                conn.proc.stdin.flush()
        except (OSError, AttributeError, ValueError) as e:
            raise McpError(f"connection lost: {e}") from e

    def _request(self, conn: Any, method: Any, params: Any, timeout: Any) -> Any:
        with self._id_lock:
            self._id += 1
            rid = self._id
        q: queue.Queue[Any] = queue.Queue()
        with conn.lock:
            if conn.closed:
                raise McpError("server closed the connection")
            conn.waiters[rid] = q
        try:
            self._send(conn, {"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
            try:
                msg = q.get(timeout=timeout)
            except queue.Empty:
                raise McpError(f"timeout waiting for {method}") from None
        finally:
            with conn.lock:
                conn.waiters.pop(rid, None)
        if msg is None:
            raise McpError("server closed the connection")
        if "error" in msg:
            raise McpError(str(msg["error"]))
        return msg.get("result", {})

    def call(self, tool: str, args: dict[str, Any], timeout: float = 120) -> Any:
        """Call a tool; return its text payload parsed as JSON when possible."""
        with self._conn_lock:
            if self.proc is None or self.proc.poll() is not None:
                self.start()
            conn = self._conn
        if self.session and "session" not in args:
            args = {**args, "session": self.session}
        res = self._request(conn, "tools/call", {"name": tool, "arguments": args}, timeout)
        text = "\n".join(
            c.get("text", "") for c in res.get("content", []) if c.get("type") == "text"
        )
        if res.get("isError"):
            raise McpError(f"{tool}: {text[:500]}")
        try:
            return legacy_senders(json.loads(text))
        except json.JSONDecodeError:
            return text
