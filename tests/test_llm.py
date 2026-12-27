"""Phase 0 tests — no live LLM required, uses httpx.MockTransport."""

import httpx
import pytest

from agent.llm import LLMClient


def make_client(handler):
    return LLMClient(
        base_url="http://test.local/v1",
        api_key="test-key",
        model="fake-model",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_chat_sends_expected_payload():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        import json

        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "model": "fake-model",
                "choices": [{"message": {"role": "assistant", "content": "hello"}}],
                "usage": {"total_tokens": 12},
            },
        )

    client = make_client(handler)
    reply = client.chat([{"role": "user", "content": "hi"}])

    assert seen["url"] == "http://test.local/v1/chat/completions"
    assert seen["auth"] == "Bearer test-key"
    assert seen["body"]["stream"] is False
    assert reply.message["content"] == "hello"
    assert reply.usage["total_tokens"] == 12


def test_chat_includes_tools_when_given():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": None}}]},
        )

    tools = [{"type": "function", "function": {"name": "ping", "parameters": {}}}]
    make_client(handler).chat([{"role": "user", "content": "ping"}], tools=tools)

    assert seen["body"]["tools"] == tools
    assert seen["body"]["tool_choice"] == "auto"


def test_http_error_propagates():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="server error")

    with pytest.raises(httpx.HTTPStatusError):
        make_client(handler).chat([{"role": "user", "content": "hi"}])


def test_models_lists_ids():
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url).endswith("/models")
        return httpx.Response(200, json={"data": [{"id": "a"}, {"id": "b"}]})

    assert make_client(handler).models() == ["a", "b"]
