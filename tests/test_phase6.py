"""Phase 6 tests — SSE streaming, structured event log, streamed tool loop."""

import json

import httpx

from agent.agent import Agent
from agent.llm import LLMClient
from agent.logging_setup import EventLog
from agent.router import ToolRegistry


def sse(events: list[dict]) -> str:
    return "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"


def test_llm_timeout_from_env(monkeypatch):
    monkeypatch.setenv("LLM_TIMEOUT", "321")
    client = LLMClient()
    assert client._client.timeout.read == 321.0


def test_chat_stream_text_deltas():
    events = [
        {"choices": [{"delta": {"role": "assistant", "content": "Hello"}}]},
        {"choices": [{"delta": {"content": " world"}}]},
    ]

    def handler(request):
        assert json.loads(request.content)["stream"] is True
        return httpx.Response(200, text=sse(events), headers={"Content-Type": "text/event-stream"})

    llm = LLMClient(http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    got = list(llm.chat_stream([{"role": "user", "content": "hi"}]))
    assert [e["text"] for e in got if e["type"] == "delta"] == ["Hello", " world"]
    assert got[-1]["message"]["content"] == "Hello world"


def test_chat_stream_assembles_tool_calls():
    events = [
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "api__", "arguments": '{"q":'}}]}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"name": "ping", "arguments": '"hi"}'}}]}}]},
    ]

    def handler(request):
        return httpx.Response(200, text=sse(events), headers={"Content-Type": "text/event-stream"})

    llm = LLMClient(http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    got = list(llm.chat_stream([{"role": "user", "content": "ping"}]))
    message = got[-1]["message"]
    assert message["tool_calls"] == [
        {"id": "c1", "type": "function", "function": {"name": "api__ping", "arguments": '{"q":"hi"}'}}
    ]


def test_event_log_redacts_secrets(tmp_path):
    log = EventLog(tmp_path / "events.jsonl")
    log.emit("test_event", Authorization="Bearer secret", nested={"GITHUB_TOKEN": "ghp_x"}, count=2)
    record = json.loads((tmp_path / "events.jsonl").read_text(encoding="utf-8").strip())
    assert record["event"] == "test_event"
    assert record["Authorization"] == "[redacted]"
    assert record["nested"]["GITHUB_TOKEN"] == "[redacted]"
    assert record["count"] == 2


def test_agent_run_stream_tool_loop():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(
                200,
                text=sse([
                    {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "local__add", "arguments": '{"a":2,"b":3}'}}]}}]}
                ]),
                headers={"Content-Type": "text/event-stream"},
            )
        return httpx.Response(
            200,
            text=sse([{"choices": [{"delta": {"content": "The answer is 5"}}]}]),
            headers={"Content-Type": "text/event-stream"},
        )

    llm = LLMClient(http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    registry = ToolRegistry()
    registry.register("local__add", "add", {}, lambda a: str(a["a"] + a["b"]), read_only=True)
    history = [{"role": "system", "content": "sys"}]
    events = list(Agent(llm, registry, log=EventLog(None, enabled=False)).run_stream("2+3?", history))
    assert any(e["type"] == "tool" and e["result"] == "5" for e in events)
    assert any(e["type"] == "delta" and e["text"] == "The answer is 5" for e in events)
    assert [m["role"] for m in history] == ["system", "user", "assistant", "tool", "assistant"]
