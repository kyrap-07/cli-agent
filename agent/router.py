"""Tool registry: namespaced tools + OpenAI-compatible tool schemas."""

from __future__ import annotations

from typing import Any, Callable

from agent.approval import ApprovalGate
from agent.budget import BudgetCap
from agent.mcp_http import HttpMCPClient
from agent.mcp_raw import StdioMCPClient, format_tool_result

MCPClientLike = StdioMCPClient | HttpMCPClient

Handler = Callable[[dict[str, Any]], str]


class ToolRegistry:
    def __init__(
        self,
        gate: ApprovalGate | None = None,
        budget: BudgetCap | None = None,
    ) -> None:
        self._handlers: dict[str, Handler] = {}
        self._schemas: dict[str, dict[str, Any]] = {}
        self._read_only: dict[str, bool] = {}
        self.gate = gate
        self.budget = budget

    @staticmethod
    def schema(name: str, description: str, parameters: dict[str, Any]) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": name,
                "description": description,
                "parameters": parameters,
            },
        }

    def register(
        self,
        name: str,
        description: str,
        parameters: dict[str, Any],
        handler: Handler,
        *,
        read_only: bool = False,
    ) -> None:
        if name in self._handlers:
            raise ValueError(f"duplicate tool: {name}")
        self._handlers[name] = handler
        self._schemas[name] = self.schema(name, description, parameters)
        self._read_only[name] = read_only

    def register_mcp(self, prefix: str, client: MCPClientLike) -> list[str]:
        """Expose an MCP server's tools as `mcp__<prefix>__<tool>`."""
        registered: list[str] = []
        for tool in client.list_tools():
            name = f"mcp__{prefix}__{tool['name']}"
            tool_name = tool["name"]
            read_only = bool(tool.get("annotations", {}).get("readOnlyHint", False))
            self.register(
                name,
                tool.get("description") or f"MCP tool {tool_name}",
                tool.get("inputSchema") or {"type": "object", "properties": {}},
                lambda args, t=tool_name, c=client: format_tool_result(c.call_tool(t, args)),
                read_only=read_only,
            )
            registered.append(name)
        return registered

    def unregister_prefix(self, prefix: str) -> None:
        for name in [n for n in self._handlers if n.startswith(prefix)]:
            del self._handlers[name]
            del self._schemas[name]
            del self._read_only[name]

    @property
    def schemas(self) -> list[dict[str, Any]]:
        return list(self._schemas.values())

    @property
    def names(self) -> list[str]:
        return list(self._handlers)

    def dispatch(self, name: str, arguments: dict[str, Any]) -> str:
        handler = self._handlers.get(name)
        if handler is None:
            return f"Error: unknown tool '{name}'"
        if self.budget and not self.budget.check(name):
            return "[blocked: tool-call budget exceeded]"
        if self.gate and not self.gate.check(name, arguments, read_only=self._read_only[name]):
            return "[denied by user]"
        if self.budget:
            self.budget.record(name)
        try:
            return handler(arguments)
        except Exception as exc:
            return f"Error calling '{name}': {exc}"
