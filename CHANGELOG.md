# Changelog

All notable changes to this project are documented here.

## [0.6.0] - 2026-12-27

### Added
- Phase 0: CLI REPL, raw `httpx` OpenAI-compatible `/chat/completions` client, `.env` config
- Phase 1: hand-written JSON-RPC 2.0 stdio MCP client with modern (`2026-07-28`) and legacy negotiation
- Phase 2: tool registry, `mcp__<server>__<tool>` registration, and raw LLM tool-calling loop
- Phase 3: direct HTTP API tools (web search, GitHub GET/create-issue) and `y/N` approval gate
- Phase 4: PDF/DOCX/XLSX/HTML/TXT ingestion with SQLite FTS5 retrieval and persisted history
- Phase 5: hand-rolled Streamable HTTP MCP client (JSON + SSE), `${VAR}` auth headers, tool-call budget
- Phase 6: SSE answer streaming, redacted JSONL event log, `cli-agent` console script
- Configurable `LLM_TIMEOUT` for slow CPU-only local models
- Cross-platform `config/mcp.json` with `${CLI_AGENT_PROJECTS_DIR}` expansion
- MIT license, CI workflow, contributing/security docs, 37 tests and E2E smoke test
