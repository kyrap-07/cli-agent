"""Phase 5 tests — tool-call budget cap."""

from agent.budget import BudgetCap
from agent.router import ToolRegistry


def test_budget_cap_and_per_tool_limit():
    budget = BudgetCap(max_calls=3, per_tool={"local__expensive": 1})
    registry = ToolRegistry(budget=budget)
    registry.register("local__expensive", "", {}, lambda _: "ok", read_only=True)
    registry.register("local__cheap", "", {}, lambda _: "ok", read_only=True)

    assert registry.dispatch("local__expensive", {}) == "ok"
    assert "budget exceeded" in registry.dispatch("local__expensive", {})
    assert registry.dispatch("local__cheap", {}) == "ok"
    assert registry.dispatch("local__cheap", {}) == "ok"
    assert "budget exceeded" in registry.dispatch("local__cheap", {})
    assert budget.status()["used"] == 3
