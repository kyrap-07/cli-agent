"""Minimal OpenAI-compatible chat client using raw HTTP (no LLM SDK).

Keeping this hand-written makes it easy to swap providers later: OpenAI,
Anthropic-compatible gateways, Gemini's OpenAI compat layer, or local Ollama.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx
from dotenv import load_dotenv

load_dotenv()


@dataclass
class LLMResponse:
    message: dict[str, Any]
    usage: dict[str, Any] = field(default_factory=dict)
    model: str = ""


class LLMClient:
    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.base_url = (
            base_url or os.getenv("LLM_BASE_URL", "http://localhost:11434/v1")
        ).rstrip("/")
        self.api_key = api_key or os.getenv("LLM_API_KEY", "ollama")
        self.model = model or os.getenv("LLM_MODEL", "qwen3:4b")
        if timeout is None:
            timeout = float(os.getenv("LLM_TIMEOUT", "120"))
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(timeout=timeout)

    @property
    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    def _payload(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None, stream: bool
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": stream,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        return payload

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> LLMResponse:
        """Send one chat-completions request. Returns the assistant message."""
        response = self._client.post(
            f"{self.base_url}/chat/completions",
            headers=self._headers,
            json=self._payload(messages, tools, stream=False),
        )
        response.raise_for_status()
        data = response.json()
        choice = data["choices"][0]
        return LLMResponse(
            message=choice["message"],
            usage=data.get("usage", {}),
            model=data.get("model", self.model),
        )

    def chat_stream(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Stream text deltas; yields {"type":"delta","text":...} and a final {"type":"message",...}."""
        with self._client.stream(
            "POST",
            f"{self.base_url}/chat/completions",
            headers=self._headers,
            json=self._payload(messages, tools, stream=True),
        ) as response:
            response.raise_for_status()
            content: list[str] = []
            tool_calls: dict[int, dict[str, Any]] = {}
            role = "assistant"
            for line in response.iter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if not data or data == "[DONE]":
                    continue
                event = json.loads(data)
                choice = (event.get("choices") or [{}])[0]
                delta = choice.get("delta", {})
                if "role" in delta:
                    role = delta["role"]
                if text := delta.get("content"):
                    content.append(text)
                    yield {"type": "delta", "text": text}
                for part in delta.get("tool_calls") or []:
                    idx = part.get("index", 0)
                    entry = tool_calls.setdefault(
                        idx,
                        {
                            "id": part.get("id", f"call_{idx}"),
                            "type": "function",
                            "function": {"name": "", "arguments": ""},
                        },
                    )
                    if part.get("id"):
                        entry["id"] = part["id"]
                    fn = part.get("function", {})
                    entry["function"]["name"] += fn.get("name", "")
                    entry["function"]["arguments"] += fn.get("arguments", "")

        message: dict[str, Any] = {"role": role, "content": "".join(content)}
        if tool_calls:
            message["tool_calls"] = [tool_calls[i] for i in sorted(tool_calls)]
        yield {"type": "message", "message": message}

    def models(self) -> list[str]:
        """List model names available on the endpoint (useful for /models)."""
        response = self._client.get(f"{self.base_url}/models", headers=self._headers)
        response.raise_for_status()
        return [m["id"] for m in response.json().get("data", [])]

    def close(self) -> None:
        if self._owns_client:
            self._client.close()
