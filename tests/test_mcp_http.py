"""Phase 5 tests — Streamable HTTP MCP client (JSON and SSE), dual-era, headers."""

import json

import httpx

from agent.mcp_http import HttpMCPClient, expand_env
from agent.mcp_raw import MODERN_VERSION


def make_client(handler) -> HttpMCPClient:
    return HttpMCPClient(
        "https://example.test/mcp",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_modern_discover_and_headers():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append((body["method"], dict(request.headers)))
        if body["method"] == "server/discover":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {
                        "supportedVersions": [MODERN_VERSION],
                        "capabilities": {"tools": {}},
                        "_meta": {
                            "io.modelcontextprotocol/serverInfo": {"name": "http-server"}
                        },
                    },
                },
            )
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": body["id"], "result": {"tools": [{"name": "ping"}]}},
        )

    client = make_client(handler)
    client.start()
    assert client.era == "modern"
    assert client.protocol_version == MODERN_VERSION
    assert client.server_info["name"] == "http-server"
    assert client.list_tools() == [{"name": "ping"}]

    assert seen[0][1]["mcp-protocol-version"] == MODERN_VERSION
    assert seen[0][1]["mcp-method"] == "server/discover"
    assert "text/event-stream" in seen[0][1]["accept"]


def test_sse_response_and_mcp_name_header():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(dict(request.headers))
        if body["method"] == "server/discover":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {"supportedVersions": [MODERN_VERSION]},
                },
            )
        sse = (
            ": keepalive\r\n"
            "event: message\r\n"
            'data: {"jsonrpc":"2.0","method":"notifications/progress","params":{"progress":1}}\r\n'
            "\r\n"
            f'data: {{"jsonrpc":"2.0","id":{body["id"]},"result":{{"content":[{{"type":"text","text":"pong"}}]}}}}\r\n'
            "\r\n"
        )
        return httpx.Response(200, text=sse, headers={"Content-Type": "text/event-stream"})

    client = make_client(handler)
    client.start()
    assert client.call_tool("ping", {}) == {"content": [{"type": "text", "text": "pong"}]}
    assert seen[1]["mcp-method"] == "tools/call"
    assert seen[1]["mcp-name"] == "ping"


def test_legacy_fallback_and_session_header():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(dict(request.headers))
        if body["method"] == "server/discover":
            return httpx.Response(
                400,
                json={"jsonrpc": "2.0", "id": body["id"], "error": {"code": -32601, "message": "Method not found"}},
            )
        if body["method"] == "initialize":
            return httpx.Response(
                200,
                headers={"Mcp-Session-Id": "sess-123"},
                json={
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {"protocolVersion": "2025-06-18", "serverInfo": {"name": "old"}},
                },
            )
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": body["id"], "result": {"tools": []}},
        )

    client = make_client(handler)
    client.start()
    assert client.era == "legacy"
    assert client._session_id == "sess-123"
    client.list_tools()
    assert seen[-1]["mcp-session-id"] == "sess-123"


def test_expand_env(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_secret")
    assert expand_env("Bearer ${GITHUB_TOKEN}") == "Bearer ghp_secret"
