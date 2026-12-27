"""Simple human-in-the-loop approval gate for non-read-only tools."""

from __future__ import annotations

import json
from typing import Any, Callable

PromptFn = Callable[[str, dict[str, Any]], bool]


def cli_prompt(name: str, args: dict[str, Any]) -> bool:
    """Ask on the terminal before running a tool that may change state."""
    preview = json.dumps(args, ensure_ascii=False)
    if len(preview) > 300:
        preview = preview[:300] + "..."
    try:
        answer = input(f"allow tool {name} with {preview}? [y/N] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return False
    return answer in {"y", "yes"}


class ApprovalGate:
    def __init__(
        self,
        *,
        allow_readonly: bool = True,
        auto_allow: set[str] | None = None,
        prompt: PromptFn | None = None,
    ) -> None:
        self.allow_readonly = allow_readonly
        self.auto_allow: set[str] = set(auto_allow or ())
        self.prompt = prompt or cli_prompt
        self.decisions: list[dict[str, Any]] = []

    def check(self, name: str, args: dict[str, Any], *, read_only: bool) -> bool:
        if name in self.auto_allow:
            allowed = True
            reason = "auto-allowed"
        elif read_only and self.allow_readonly:
            allowed = True
            reason = "read-only"
        else:
            allowed = bool(self.prompt(name, args))
            reason = "user-approved" if allowed else "user-denied"
        self.decisions.append({"tool": name, "allowed": allowed, "reason": reason})
        return allowed
