"""Phase 1 tests — JSON-RPC framing and dual-era negotiation, no real subprocess."""

import io
import json
import os

import pytest

from agent.mcp_raw import (
    LEGACY_VERSION,
    MODERN_VERSION,
    JsonRpcPeer,
    MCPError,
    StdioMCPClient,
    format_tool_result,
    resolve_stdio_command,
)


class FakeWriter:
    def __init__(self) -> None:
        self.messages: list[dict] = []

    def write(self, data: bytes) -> int:
        self.messages.append(json.loads(data.decode("utf-8")))
        return len(data)

    def flush(self) -> None:
        pass


def make_peer(replies: list[dict]) -> tuple[JsonRpcPeer, FakeWriter]:
    data = "".join(json.dumps(r) + "\n" for r in replies).encode("utf-8")
    writer = FakeWriter()
    return JsonRpcPeer(io.BytesIO(data), writer), writer


def test_peer_request_id_matching_and_notifications():
    replies = [
        {"jsonrpc": "2.0", "method": "notifications/message", "params": {"data": "hi"}},
        {"jsonrpc": "2.0", "id": 1, "result": {"ok": True}},
    ]
    peer, writer = make_peer(replies)
    assert peer.request("tools/list") == {"ok": True}
    assert writer.messages[0]["method"] == "tools/list"
    assert writer.messages[0]["id"] == 1


def test_peer_raises_mcp_error():
    replies = [
        {"jsonrpc": "2.0", "id": 1, "error": {"code": -32601, "message": "Method not found"}},
    ]
    peer, _ = make_peer(replies)
    with pytest.raises(MCPError) as exc:
        peer.request("nope")
    assert exc.value.code == -32601


def test_negotiate_modern_era():
    discover = {
        "jsonrpc": "2.0",
        "id": "discover-1",
        "result": {
            "supportedVersions": [MODERN_VERSION],
            "capabilities": {"tools": {}},
            "_meta": {"io.modelcontextprotocol/serverInfo": {"name": "test-server"}},
        },
    }
    peer, writer = make_peer([discover])
    client = StdioMCPClient(["fake"])
    client._proc = object()  # type: ignore[assignment]
    client._peer = peer
    client._negotiate()

    assert client.era == "modern"
    assert client.protocol_version == MODERN_VERSION
    assert client.server_info["name"] == "test-server"
    assert writer.messages[0]["method"] == "server/discover"
    assert (
        writer.messages[0]["params"]["_meta"]["io.modelcontextprotocol/protocolVersion"]
        == MODERN_VERSION
    )


def test_negotiate_legacy_fallback():
    replies = [
        {"jsonrpc": "2.0", "id": "discover-1", "error": {"code": -32601, "message": "Method not found"}},
        {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {
                "protocolVersion": LEGACY_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "legacy-server"},
            },
        },
    ]
    peer, writer = make_peer(replies)
    client = StdioMCPClient(["fake"])
    client._proc = object()  # type: ignore[assignment]
    client._peer = peer
    client._negotiate()

    assert client.era == "legacy"
    assert client.protocol_version == LEGACY_VERSION
    assert [m["method"] for m in writer.messages] == [
        "server/discover",
        "initialize",
        "notifications/initialized",
    ]


def test_modern_requests_include_meta():
    discover = {"jsonrpc": "2.0", "id": "discover-1", "result": {"supportedVersions": [MODERN_VERSION]}}
    tools = {"jsonrpc": "2.0", "id": 1, "result": {"tools": [{"name": "echo"}]}}
    peer, writer = make_peer([discover, tools])
    client = StdioMCPClient(["fake"])
    client._proc = object()  # type: ignore[assignment]
    client._peer = peer
    client._negotiate()
    assert client.list_tools() == [{"name": "echo"}]
    assert writer.messages[1]["method"] == "tools/list"
    assert "io.modelcontextprotocol/protocolVersion" in writer.messages[1]["params"]["_meta"]


def test_resolve_stdio_command_wraps_windows_npm_shims(monkeypatch):
    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setattr("agent.mcp_raw.shutil.which", lambda name: "C:\\bin\\npx.cmd" if name == "npx" else None)
    assert resolve_stdio_command(["npx", "-y", "pkg"]) == [
        "cmd.exe", "/c", "C:\\bin\\npx.cmd", "-y", "pkg"
    ]
    monkeypatch.setattr("agent.mcp_raw.shutil.which", lambda name: "C:\\bin\\python.exe")
    assert resolve_stdio_command(["python", "server.py"]) == ["python", "server.py"]


def test_resolve_stdio_command_posix_unchanged(monkeypatch):
    monkeypatch.setattr(os, "name", "posix")
    assert resolve_stdio_command(["npx", "-y", "pkg"]) == ["npx", "-y", "pkg"]


def test_format_tool_result():
    assert format_tool_result({"content": [{"type": "text", "text": "hello"}]}) == "hello"
    out = format_tool_result(
        {"isError": True, "content": [{"type": "text", "text": "boom"}]}
    )
    assert "[MCP tool reported an error]" in out
    assert "boom" in out
