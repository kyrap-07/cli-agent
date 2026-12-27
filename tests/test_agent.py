"""Phase 2 tests — tool registry and LLM <-> tool loop with a fake LLM."""

from agent.agent import Agent
from agent.llm import LLMClient, LLMResponse
from agent.router import ToolRegistry


class FakeLLM(LLMClient):
    def __init__(self, replies: list[dict]) -> None:
        self.replies = list(replies)
        self.seen: list[dict] = []

    def chat(self, messages, tools=None):
        self.seen.append({"messages": list(messages), "tools": tools})
        return LLMResponse(message=self.replies.pop(0))


def test_registry_dispatch_and_schemas():
    registry = ToolRegistry()
    registry.register("local__add", "Add numbers", {"type": "object"}, lambda a: a["x"] + 1)
    assert registry.dispatch("local__add", {"x": 4}) == 5
    assert "Error: unknown tool" in registry.dispatch("nope", {})
    assert registry.schemas[0]["function"]["name"] == "local__add"
    registry.unregister_prefix("local__")
    assert registry.names == []


def test_agent_loop_calls_tool_then_answers():
    registry = ToolRegistry()
    registry.register("local__time", "Get time", {"type": "object"}, lambda _: "12:00")
    llm = FakeLLM(
        [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {"id": "c1", "function": {"name": "local__time", "arguments": "{}"}}
                ],
            },
            {"role": "assistant", "content": "It is 12:00."},
        ]
    )
    history = [{"role": "system", "content": "sys"}]
    answer = Agent(llm, registry).run("what time is it?", history)

    assert answer == "It is 12:00."
    assert len(llm.seen) == 2
    assert llm.seen[0]["tools"] == registry.schemas
    assert history[-2] == {"role": "tool", "tool_call_id": "c1", "content": "12:00"}
    assert [m["role"] for m in history] == ["system", "user", "assistant", "tool", "assistant"]


def test_agent_handles_bad_json_arguments():
    registry = ToolRegistry()
    llm = FakeLLM(
        [
            {
                "role": "assistant",
                "tool_calls": [
                    {"id": "c1", "function": {"name": "local__x", "arguments": "{oops"}}
                ],
            },
            {"role": "assistant", "content": "recovered"},
        ]
    )
    history = [{"role": "system", "content": "sys"}]
    assert Agent(llm, registry).run("hi", history) == "recovered"
    assert "invalid JSON" in history[-2]["content"]


def test_agent_stops_at_max_turns():
    llm = FakeLLM(
        [
            {
                "role": "assistant",
                "tool_calls": [
                    {"id": f"c{i}", "function": {"name": "missing", "arguments": "{}"}}
                ],
            }
            for i in range(5)
        ]
    )
    history = [{"role": "system", "content": "sys"}]
    assert "max tool turns" in Agent(llm, registry=ToolRegistry(), max_turns=3).run("loop", history)
