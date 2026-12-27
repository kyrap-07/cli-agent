"""The core agent loop: LLM <-> tool router, written without any agent framework."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from typing import Any

from agent.llm import LLMClient, LLMResponse
from agent.logging_setup import EventLog, get_log
from agent.router import ToolRegistry


class Agent:
    def __init__(
        self,
        llm: LLMClient,
        registry: ToolRegistry,
        *,
        max_turns: int = 8,
        log: EventLog | None = None,
    ) -> None:
        self.llm = llm
        self.registry = registry
        self.max_turns = max_turns
        self.log = log or get_log()

    def _dispatch(self, call: dict[str, Any]) -> tuple[str, str, float]:
        fn = call.get("function", {})
        name = fn.get("name", "")
        raw_args = fn.get("arguments") or "{}"
        started = time.perf_counter()
        try:
            args = json.loads(raw_args)
        except json.JSONDecodeError:
            result = f"Error: invalid JSON arguments: {raw_args}"
        else:
            result = self.registry.dispatch(name, args)
        elapsed = time.perf_counter() - started
        self.log.emit(
            "tool_call",
            tool=name,
            elapsed_ms=round(elapsed * 1000, 1),
            result_chars=len(result),
            blocked=result.startswith("[blocked:") or result.startswith("[denied"),
        )
        return name, result, elapsed

    def run(self, user_text: str, history: list[dict[str, Any]]) -> str:
        """Append one user turn, loop over tool calls, return the final text."""
        history.append({"role": "user", "content": user_text})
        self.log.emit("turn_start", chars=len(user_text), tools=len(self.registry.schemas))
        tools = self.registry.schemas or None

        for turn in range(self.max_turns):
            reply: LLMResponse = self.llm.chat(history, tools=tools)
            message = reply.message
            history.append(message)
            calls = message.get("tool_calls") or []
            self.log.emit(
                "llm_reply",
                turn=turn,
                tool_calls=len(calls),
                chars=len(message.get("content") or ""),
                usage=reply.usage,
            )
            if not calls:
                return message.get("content") or ""
            for call in calls:
                _name, result, _elapsed = self._dispatch(call)
                history.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id"),
                        "content": result,
                    }
                )

        return "(stopped: reached max tool turns)"

    def run_stream(
        self, user_text: str, history: list[dict[str, Any]]
    ) -> Iterator[dict[str, Any]]:
        """Stream text deltas and tool events, updating `history` the same way as `run`."""
        history.append({"role": "user", "content": user_text})
        self.log.emit("turn_start", chars=len(user_text), tools=len(self.registry.schemas))
        tools = self.registry.schemas or None

        for turn in range(self.max_turns):
            message: dict[str, Any] | None = None
            for event in self.llm.chat_stream(history, tools=tools):
                if event["type"] == "delta":
                    yield event
                else:
                    message = event["message"]
            if message is None:
                raise RuntimeError("LLM stream ended without an assistant message")
            history.append(message)
            calls = message.get("tool_calls") or []
            self.log.emit(
                "llm_reply",
                turn=turn,
                tool_calls=len(calls),
                chars=len(message.get("content") or ""),
            )
            if not calls:
                yield {"type": "final", "text": message.get("content") or ""}
                return
            for call in calls:
                name, result, elapsed = self._dispatch(call)
                history.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id"),
                        "content": result,
                    }
                )
                yield {
                    "type": "tool",
                    "name": name,
                    "result": result,
                    "elapsed_ms": round(elapsed * 1000, 1),
                }

        yield {"type": "final", "text": "(stopped: reached max tool turns)"}
