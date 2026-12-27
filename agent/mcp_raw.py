"""Hand-rolled MCP client over stdio (JSON-RPC 2.0, newline-delimited).

Built from scratch to learn the protocol. Supports both protocol eras:
  - modern (2026-07-28): `server/discover`, per-request `_meta`, no handshake
  - legacy (<= 2025-11-25): `initialize` + `notifications/initialized`

Later phases replace this with the official `mcp` SDK, but the tool interface
(list_tools / call_tool) stays the same.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from typing import Any, BinaryIO

MODERN_VERSION = "2026-07-28"
LEGACY_VERSION = "2025-06-18"
META_PREFIX = "io.modelcontextprotocol/"
CLIENT_INFO = {"name": "cli-agent", "version": "0.1"}


def resolve_stdio_command(command: list[str]) -> list[str]:
    """Make cross-platform config commands launchable on Windows.

    npm/npx/pnpm ship as `.cmd` shims there, which CreateProcess cannot execute
    without cmd.exe. On POSIX (and for native executables) the command is unchanged.
    """
    if os.name != "nt" or not command:
        return list(command)
    found = shutil.which(command[0])
    if found and not found.lower().endswith((".cmd", ".bat")):
        return list(command)
    if found is None and command[0].lower() not in {"npx", "npm", "pnpm", "yarn"}:
        return list(command)
    return ["cmd.exe", "/c", found or command[0], *command[1:]]


class MCPError(Exception):
    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(f"MCP error {code}: {message}")
        self.code = code
        self.data = data


class JsonRpcPeer:
    """One newline-delimited JSON-RPC 2.0 stream pair."""

    def __init__(self, reader: BinaryIO, writer: BinaryIO) -> None:
        self._reader = reader
        self._writer = writer
        self._next_id = 1

    def send(self, message: dict[str, Any]) -> None:
        line = json.dumps(message, separators=(",", ":"), ensure_ascii=False) + "\n"
        self._writer.write(line.encode("utf-8"))
        self._writer.flush()

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        message: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        self.send(message)

    def request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        request_id: str | int | None = None,
    ) -> dict[str, Any]:
        rid = self._next_id if request_id is None else request_id
        if request_id is None:
            self._next_id += 1
        message: dict[str, Any] = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None:
            message["params"] = params
        self.send(message)

        while True:
            raw = self._reader.readline()
            if not raw:
                raise ConnectionError("MCP server closed stdout before responding")
            msg = json.loads(raw.decode("utf-8"))
            # Ignore server notifications and server-initiated requests for now.
            if msg.get("id") != rid:
                continue
            if "error" in msg:
                err = msg["error"]
                raise MCPError(err["code"], err["message"], err.get("data"))
            return msg.get("result", {})


class StdioMCPClient:
    """Launches an MCP server subprocess and talks to it over stdin/stdout."""

    def __init__(
        self,
        command: list[str],
        *,
        env: dict[str, str] | None = None,
        cwd: str | None = None,
    ) -> None:
        self.command = command
        self.env = {**os.environ, **(env or {})}
        self.cwd = cwd
        self.era: str = ""
        self.protocol_version: str = ""
        self.server_info: dict[str, Any] = {}
        self._proc: subprocess.Popen | None = None
        self._peer: JsonRpcPeer | None = None

    def _meta(self, version: str) -> dict[str, Any]:
        return {
            f"{META_PREFIX}protocolVersion": version,
            f"{META_PREFIX}clientInfo": CLIENT_INFO,
            f"{META_PREFIX}clientCapabilities": {},
        }

    def start(self) -> None:
        if self._proc is not None:
            return
        self._proc = subprocess.Popen(
            resolve_stdio_command(self.command),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=None,  # server logs go to our terminal, never pollute stdout
            env=self.env,
            cwd=self.cwd,
            bufsize=0,
        )
        assert self._proc.stdin is not None and self._proc.stdout is not None
        self._peer = JsonRpcPeer(self._proc.stdout, self._proc.stdin)
        try:
            self._negotiate()
        except Exception:
            self.close()
            raise

    def _negotiate(self) -> None:
        assert self._peer is not None
        version = MODERN_VERSION
        try:
            result = self._peer.request(
                "server/discover",
                {"_meta": self._meta(version)},
                request_id="discover-1",
            )
        except MCPError as exc:
            if exc.code == -32022 and isinstance(exc.data, dict):
                supported = [
                    v for v in exc.data.get("supported", [])
                    if v.startswith("2026-") or v.startswith("2027-")
                ]
                if supported:
                    version = supported[0]
                    result = self._peer.request(
                        "server/discover",
                        {"_meta": self._meta(version)},
                        request_id="discover-1",
                    )
                else:
                    raise
            else:
                # Not a modern server: fall back to the legacy initialize handshake.
                result = self._peer.request(
                    "initialize",
                    {
                        "protocolVersion": LEGACY_VERSION,
                        "capabilities": {},
                        "clientInfo": CLIENT_INFO,
                    },
                )
                self._peer.notify("notifications/initialized")
                self.era = "legacy"
                self.protocol_version = result.get("protocolVersion", LEGACY_VERSION)
                self.server_info = result.get("serverInfo", {})
                return

        self.era = "modern"
        self.protocol_version = version
        self.server_info = result.get("_meta", {}).get(f"{META_PREFIX}serverInfo", {})

    def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if self._peer is None:
            raise RuntimeError("MCP client is not started")
        params = dict(params or {})
        if self.era == "modern":
            params["_meta"] = self._meta(self.protocol_version)
        return self._peer.request(method, params)

    def list_tools(self) -> list[dict[str, Any]]:
        return self.request("tools/list", {}).get("tools", [])

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.request("tools/call", {"name": name, "arguments": arguments or {}})

    def close(self) -> None:
        if self._proc is None:
            return
        try:
            if self._proc.stdin:
                self._proc.stdin.close()
        except OSError:
            pass
        try:
            self._proc.terminate()
            self._proc.wait(timeout=5)
        except (subprocess.TimeoutExpired, OSError):
            self._proc.kill()
        self._proc = None
        self._peer = None

    def __enter__(self) -> StdioMCPClient:
        self.start()
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()


def format_tool_result(result: dict[str, Any]) -> str:
    """Render MCP `tools/call` content blocks (text, image, resource)."""
    parts: list[str] = []
    for block in result.get("content", []):
        kind = block.get("type")
        if kind == "text":
            parts.append(block.get("text", ""))
        elif kind == "image":
            parts.append(f"[image {block.get('mimeType', '?')}, {len(block.get('data', ''))} b64 chars]")
        elif kind == "resource":
            parts.append(f"[resource {block.get('resource', {}).get('uri', '?')}]")
        else:
            parts.append(json.dumps(block))
    if result.get("isError"):
        parts.insert(0, "[MCP tool reported an error]")
    return "\n".join(parts) or "(empty result)"
