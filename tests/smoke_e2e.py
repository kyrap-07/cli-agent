"""Self-contained end-to-end smoke test: mock LLM HTTP API + real MCP stdio."""

from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.docs import ingest  # noqa: E402

SAMPLE = ROOT / "data" / "sample.txt"
SAMPLE.parent.mkdir(parents=True, exist_ok=True)
SAMPLE.write_text(
    "MCP is the Model Context Protocol. It uses JSON-RPC 2.0 over stdio or "
    "Streamable HTTP. Clients call tools/list and tools/call on MCP servers.",
    encoding="utf-8",
)
ingest(SAMPLE)


def run_cli(port: int, commands: str, *, mock_tool: str | None = None) -> str:
    env = os.environ.copy()
    env["LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
    env["LLM_MODEL"] = "mock-tool-model"
    if mock_tool:
        env["MOCK_TOOL"] = mock_tool

    server = subprocess.Popen(
        [sys.executable, "tests/mock_llm_server.py", "--port", str(port)],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/models", timeout=0.5).read()
                break
            except Exception:
                time.sleep(0.1)
        else:
            raise RuntimeError("mock server did not start")

        proc = subprocess.run(
            [sys.executable, "main.py"],
            input=commands,
            text=True,
            capture_output=True,
            cwd=ROOT,
            env=env,
            timeout=180,
        )
        assert proc.returncode == 0, f"main.py failed: {proc.stderr}"
        return proc.stdout
    finally:
        server.terminate()
        server.wait(timeout=5)


# Scenario 1: MCP discovery + tool-calling loop + doc retrieval tools
out = run_cli(
    8771,
    "\n".join(
        ["/tools", "/docs", "/mcp connect everything", "/tools", "explain mcp", "/history", "/exit"]
    )
    + "\n",
)
assert "api__search_web" in out
assert "local__search_docs" in out
assert "connected to everything: era=modern version=2026-07-28" in out
assert "mcp__everything__echo" in out
assert "Mock answer" in out
assert "[tool_calls:" in out

# Scenario 2: approval gate blocks a write tool when user says "n"
out2 = run_cli(
    8772,
    "create an issue\nn\n/gate\n/exit\n",
    mock_tool="api__github_create_issue",
)
assert "allow tool api__github_create_issue" in out2
assert "[denied by user]" in out2
assert "user-denied" in out2

print("E2E SMOKE OK (MCP + tool loop + approval gate)")
