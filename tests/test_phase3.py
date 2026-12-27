"""Phase 3 tests — approval gate and direct HTTP API tools (no real network)."""

import httpx
import pytest

from agent.tools import api_tools
from agent.approval import ApprovalGate
from agent.router import ToolRegistry


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


def test_approval_gate_readonly_and_denied_write():
    gate = ApprovalGate(allow_readonly=True, prompt=lambda *_: False)
    registry = ToolRegistry(gate)
    registry.register("api__read", "read", {}, lambda _: "ok", read_only=True)
    registry.register("api__write", "write", {}, lambda _: "mutated", read_only=False)

    assert registry.dispatch("api__read", {}) == "ok"
    assert registry.dispatch("api__write", {}) == "[denied by user]"
    assert [d["reason"] for d in gate.decisions] == ["read-only", "user-denied"]

    gate.auto_allow.add("api__write")
    assert registry.dispatch("api__write", {}) == "mutated"
    assert gate.decisions[-1]["reason"] == "auto-allowed"


def test_search_web_tavily(monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test")
    monkeypatch.delenv("BRAVE_API_KEY", raising=False)
    seen = {}

    def fake_post(url, json, timeout):
        seen["url"] = url
        seen["body"] = json
        return FakeResponse({"results": [{"title": "MCP", "url": "https://mcp.io", "content": "spec"}]})

    monkeypatch.setattr(api_tools.httpx, "post", fake_post)
    out = api_tools.search_web({"query": "what is mcp"})
    assert "what is mcp" == seen["body"]["query"]
    assert "https://mcp.io" in out


def test_search_web_missing_key(monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    monkeypatch.delenv("BRAVE_API_KEY", raising=False)
    assert "TAVILY_API_KEY" in api_tools.search_web({"query": "hi"})


def test_github_get_path_allowlist():
    assert "Error: path must start" in api_tools.github_get({"path": "/admin"})


def test_github_get_request(monkeypatch):
    seen = {}

    def fake_get(url, headers, timeout):
        seen["url"] = url
        return FakeResponse({"full_name": "octocat/hello"})

    monkeypatch.setattr(api_tools.httpx, "get", fake_get)
    assert "octocat/hello" in api_tools.github_get({"path": "/repos/octocat/hello"})
    assert seen["url"].endswith("/repos/octocat/hello")


def test_register_api_tools():
    registry = ToolRegistry()
    api_tools.register_api_tools(registry)
    assert "api__search_web" in registry.names
    assert "api__github_create_issue" in registry.names
