# cli-agent — Terminal AI assistant built on raw APIs + MCP

[![tests](https://github.com/kyrap-07/cli-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/kyrap-07/cli-agent/actions/workflows/tests.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![python](https://img.shields.io/badge/python-3.14%2B-3776AB.svg)](https://www.python.org/)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)

A learning project: an all-purpose CLI assistant with **no UI framework and no agent
framework**. You write the HTTP calls, the tool-calling loop, and (in Phase 1) the
MCP JSON-RPC client yourself.

## Setup

```powershell
cd projects/cli-agent
py -3.14 -m pip install -r requirements.txt
copy .env.example .env
py -3.14 -m pytest -q
py -3.14 main.py
```

LLM defaults to a local Ollama OpenAI-compatible endpoint
(`http://localhost:11434/v1`, model `qwen3:4b`). To use another provider, change
`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` in `.env`. On CPU-only machines, raise
`LLM_TIMEOUT` (seconds, default 120). Pull the model first:

```powershell
ollama pull qwen3:4b
```

**No LLM installed yet?** Run the included mock OpenAI-compatible server — it
speaks the exact same HTTP API and executes one real tool call per turn, so you
can test the whole stack offline:

```powershell
py -3.14 tests/mock_llm_server.py --port 8765
# in a second terminal:
# set LLM_BASE_URL=http://127.0.0.1:8765/v1 and LLM_MODEL=mock-tool-model in .env
py -3.14 main.py
```

For optional document parsers (PDF/DOCX/XLSX/HTML): `py -3.14 -m pip install -r requirements-docs.txt`

## How it fits together

```
main.py (REPL + slash commands)
  └─ agent/agent.py        raw LLM -> tool_calls -> dispatch -> tool results -> LLM
       ├─ agent/llm.py     /chat/completions + SSE streaming on httpx
       ├─ agent/router.py  namespaced tool schemas + dispatch
       │    ├─ agent/approval.py   y/N gate for write tools
       │    ├─ agent/budget.py     global / per-tool call cap
       │    ├─ agent/tools/api_tools.py   Tavily / Brave / GitHub REST
       │    ├─ agent/docs.py       PDF/DOCX/XLSX/HTML/TXT + SQLite FTS5
       │    ├─ agent/mcp_raw.py    stdio JSON-RPC 2.0 (hand-rolled)
       │    └─ agent/mcp_http.py   Streamable HTTP JSON-RPC + SSE (hand-rolled)
       └─ agent/logging_setup.py  JSONL events with secret redaction
```

Every API call is plain `httpx`; every MCP message is hand-built JSON-RPC 2.0.
No UI framework, no LLM SDK, no agent framework.

## Status

### Phase 0 — Raw LLM API + CLI REPL ✅
- `agent/llm.py`: hand-written `/chat/completions` and `/models` client on `httpx`
- `main.py`: terminal REPL with `/help`, `/models`, `/model`, `/history`, `/clear`, `/exit`
- Tests use `httpx.MockTransport` (no live API needed)

### Phase 1 — Hand-rolled MCP stdio client ✅
- `agent/mcp_raw.py`: newline-delimited JSON-RPC 2.0 over subprocess stdin/stdout
- Dual-era negotiation: probes `server/discover` (modern `2026-07-28`), falls back
  to `initialize` + `notifications/initialized` (legacy `<= 2025-11-25`)
- `tools/list`, `tools/call`, plus `format_tool_result()` for content blocks
- `config/mcp.json`: server definitions (`everything`, read-only `filesystem`)
- REPL commands: `/mcp servers`, `/mcp connect <name>`, `/mcp list`,
  `/mcp call <tool> [json]`, `/mcp info`, `/mcp disconnect`

Try it:

```
you> /mcp connect everything
you> /mcp list
you> /mcp call echo {"message":"hello MCP"}
you> /mcp call get-sum {"a":7,"b":5}
```

### Phase 2 — MCP tools inside the agent loop ✅
- `agent/router.py`: registers tools as `mcp__<server>__<tool>` with their JSON Schema
- `agent/agent.py`: the raw `LLM -> tool_calls -> dispatch -> tool results -> LLM` loop
- `/tools` lists everything currently exposed to the model; `/history` shows tool turns

### Phase 3 — Direct HTTP API tools + approval gate ✅
- `agent/tools/api_tools.py`: `api__search_web` (Tavily or Brave), `api__github_get` (allowlisted GET), `api__github_create_issue` (write)
- `agent/approval.py`: read-only tools run freely; write tools require `y/N` confirmation unless auto-allowed via `/allow <tool>`; `/gate` shows decisions
- MCP tool `annotations.readOnlyHint` is respected by the same gate

### Phase 4 — Document analysis + retrieval + persisted history ✅
- `agent/docs.py`: extracts PDF/DOCX/XLSX/HTML/TXT, chunks with overlap, indexes into SQLite FTS5 (BM25)
- Exposes `local__search_docs` and `local__list_docs` as tools the LLM can call itself
- `agent/history.py`: append-only `data/history.jsonl`; `/load` restores the last session
- CLI: `/ingest <file>`, `/docs`, `/load`
- `tests/mock_llm_server.py` + `tests/smoke_e2e.py`: full offline E2E verification

### Phase 5 — Streamable HTTP MCP + remote GitHub MCP + tool budget ✅
- `agent/mcp_http.py`: hand-rolled Streamable HTTP JSON-RPC client — `application/json` **and**
  `text/event-stream` (SSE) responses, `MCP-Protocol-Version` / `Mcp-Method` / `Mcp-Name` headers,
  `${VAR}` expansion in auth headers, modern `server/discover` with legacy `initialize` fallback
- `config/mcp.json`: adds `everything-http` (`http://127.0.0.1:3001/mcp`) and `github-remote`
  (`https://api.githubcopilot.com/mcp/` with `Bearer ${GITHUB_TOKEN}`)
- `agent/budget.py`: `BudgetCap` (global + per-tool tool-call limit); `/budget [max_calls]`
- `/mcp connect <name>` auto-detects `"url"` (HTTP) vs `"command"` (stdio)

Try a remote-style server locally:

```powershell
npx -y @modelcontextprotocol/server-everything@2.5.0 streamableHttp
# in a second terminal:
py -3.14 main.py
# you> /mcp servers
# you> /mcp connect everything-http
# you> /mcp info
# you> /mcp call get-sum {"a":7,"b":5}
```

### Phase 6 — Streaming, structured logs, packaging ✅
- `agent/llm.py`: `chat_stream()` parses SSE `data:` frames and reassembles text deltas / tool calls
- `agent/agent.py`: `run_stream()` streams deltas and emits tool events while updating history
- REPL: streamed answers by default; `/stream off`, `--no-stream`
- `agent/logging_setup.py`: append-only JSONL events in `data/logs/agent.jsonl` with secret redaction;
  `--log <path>` or `CLI_AGENT_LOG=0` to disable, `CLI_AGENT_LOG_STDERR=1` for debug
- `pyproject.toml`: installable package with `cli-agent` console script (`pip install -e .`)

```powershell
py -3.14 -m pip install -e .
cli-agent            # or: %LOCALAPPDATA%\Python\pythoncore-3.14-64\Scripts\cli-agent.exe
```

### Live verification (real Ollama LLM + HTTP MCP)

```powershell
ollama serve
ollama pull qwen3:4b
npx -y @modelcontextprotocol/server-everything@2.5.0 streamableHttp
# second terminal:
py -3.14 main.py
# you> /mcp connect everything-http
# you> /allow mcp__everything-http__get-sum
# you> Please use the mcp__everything-http__get-sum tool to compute the sum of 17 and 25.
# agent> 42
```

Verified end-to-end on both `qwen3:0.6b` (fast) and `qwen3:4b` with real tool dispatch
(`mcp__everything-http__get-sum` → `42`) and redacted JSONL event logging. On CPU-only
hosts `qwen3:4b` can take several minutes per turn — set `LLM_TIMEOUT=900` in `.env`.

## Configuration notes

`config/mcp.json` is cross-platform and uses `${VAR}` expansion for env values.
`filesystem` defaults to `${CLI_AGENT_PROJECTS_DIR}` (the parent of this repo);
override it in `.env` to point at another directory. `github-remote` expects
`GITHUB_TOKEN` in the environment.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md), and [CHANGELOG.md](CHANGELOG.md).

