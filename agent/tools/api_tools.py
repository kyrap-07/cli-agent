"""Direct external HTTP API tools (no MCP involved) — the other half of the router.

Each tool is a plain function taking a dict of arguments and returning text for
the LLM. This is where you practice real API auth, query params, and limits.
"""

from __future__ import annotations

import json
import os

import httpx
from dotenv import load_dotenv

from agent.router import ToolRegistry

load_dotenv()

GITHUB_API = "https://api.github.com"
MAX_CHARS = 4000


def _truncate(text: str) -> str:
    return text if len(text) <= MAX_CHARS else text[:MAX_CHARS] + "\n...[truncated]"


def search_web(args: dict) -> str:
    """Search the web via Tavily or Brave, whichever API key is configured."""
    query = str(args.get("query", "")).strip()
    if not query:
        return "Error: query is required"
    limit = min(max(int(args.get("max_results", 5)), 1), 10)

    tavily_key = os.getenv("TAVILY_API_KEY")
    if tavily_key:
        resp = httpx.post(
            "https://api.tavily.com/search",
            json={"api_key": tavily_key, "query": query, "max_results": limit},
            timeout=20.0,
        )
        resp.raise_for_status()
        items = resp.json().get("results", [])
        return _truncate(
            "\n\n".join(
                f"{i}. {it.get('title', '')}\n   {it.get('url', '')}\n   {it.get('content', '')}"
                for i, it in enumerate(items, 1)
            )
            or "(no results)"
        )

    brave_key = os.getenv("BRAVE_API_KEY")
    if brave_key:
        resp = httpx.get(
            "https://api.search.brave.com/res/v1/web/search",
            params={"q": query, "count": limit},
            headers={"X-Subscription-Token": brave_key, "Accept": "application/json"},
            timeout=20.0,
        )
        resp.raise_for_status()
        items = resp.json().get("web", {}).get("results", [])
        return _truncate(
            "\n\n".join(
                f"{i}. {it.get('title', '')}\n   {it.get('url', '')}\n   {it.get('description', '')}"
                for i, it in enumerate(items, 1)
            )
            or "(no results)"
        )

    return "Error: set TAVILY_API_KEY or BRAVE_API_KEY in .env to enable web search"


def github_get(args: dict) -> str:
    """Read-only GitHub REST GET with a path allowlist."""
    path = str(args.get("path", ""))
    if not path.startswith("/"):
        path = "/" + path
    allowed = ("/repos/", "/users/", "/search/")
    if not path.startswith(allowed):
        return f"Error: path must start with one of {allowed}"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "cli-agent",
    }
    token = os.getenv("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    resp = httpx.get(GITHUB_API + path, headers=headers, timeout=20.0)
    resp.raise_for_status()
    return _truncate(json.dumps(resp.json(), indent=2, ensure_ascii=False))


def github_create_issue(args: dict) -> str:
    """Write tool: create a GitHub issue (goes through the approval gate)."""
    token = os.getenv("GITHUB_TOKEN")
    if not token:
        return "Error: set GITHUB_TOKEN in .env to create issues"
    repo = str(args.get("repo", ""))
    title = str(args.get("title", "")).strip()
    body = str(args.get("body", ""))
    if not repo or "/" not in repo or not title:
        return "Error: 'repo' (owner/name) and 'title' are required"
    resp = httpx.post(
        f"{GITHUB_API}/repos/{repo}/issues",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "User-Agent": "cli-agent",
        },
        json={"title": title, "body": body},
        timeout=20.0,
    )
    resp.raise_for_status()
    data = resp.json()
    return f"Created issue #{data.get('number')}: {data.get('html_url')}"


def register_api_tools(registry: ToolRegistry) -> None:
    registry.register(
        "api__search_web",
        "Search the live web for current information. Returns titles, URLs and snippets.",
        {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query"},
                "max_results": {"type": "integer", "description": "Number of results (1-10)", "default": 5},
            },
            "required": ["query"],
        },
        search_web,
        read_only=True,
    )
    registry.register(
        "api__github_get",
        "Read public or authenticated GitHub REST API data via GET path, e.g. /repos/owner/name.",
        {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "API path starting with /repos/, /users/ or /search/"}},
            "required": ["path"],
        },
        github_get,
        read_only=True,
    )
    registry.register(
        "api__github_create_issue",
        "Create a new issue in a GitHub repository (requires approval).",
        {
            "type": "object",
            "properties": {
                "repo": {"type": "string", "description": "owner/name"},
                "title": {"type": "string"},
                "body": {"type": "string", "description": "Issue body in Markdown"},
            },
            "required": ["repo", "title"],
        },
        github_create_issue,
        read_only=False,
    )
