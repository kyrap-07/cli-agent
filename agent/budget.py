"""Tool-call budget guard (a lightweight cousin of the x402 spending gate).

Limits how many tool calls an agent session may make overall or per tool, so a
runaway LLM loop cannot spin forever or hit paid APIs unlimited times.
"""

from __future__ import annotations

from collections import Counter
from typing import Any


class BudgetCap:
    def __init__(
        self,
        max_calls: int = 100,
        per_tool: dict[str, int] | None = None,
    ) -> None:
        self.max_calls = max_calls
        self.per_tool: dict[str, int] = dict(per_tool or {})
        self.calls: Counter[str] = Counter()

    @property
    def used(self) -> int:
        return sum(self.calls.values())

    def check(self, name: str) -> bool:
        if self.used >= self.max_calls:
            return False
        limit = self.per_tool.get(name)
        if limit is not None and self.calls[name] >= limit:
            return False
        return True

    def record(self, name: str) -> None:
        self.calls[name] += 1

    def status(self) -> dict[str, Any]:
        return {
            "max_calls": self.max_calls,
            "used": self.used,
            "per_tool_limits": self.per_tool,
            "by_tool": dict(self.calls),
        }
