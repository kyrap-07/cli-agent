# Contributing

Contributions are welcome — especially around MCP protocol support, tool safety,
document retrieval, and making the CLI work smoothly on more platforms.

## Local setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
pip install -e ".[test,docs]"
pytest -q
python tests/smoke_e2e.py
```

To test against a real LLM, install Ollama and run `ollama serve` + `ollama pull qwen3:4b`,
then copy `.env.example` to `.env`. No LLM? `python tests/mock_llm_server.py --port 8765`
speaks the same OpenAI-compatible HTTP API offline.

## Guidelines

- Keep the core hand-rolled: raw `httpx` for HTTP, hand-written JSON-RPC for MCP.
  No LLM SDKs, agent frameworks, or UI frameworks.
- Add tests for new tools, protocol negotiation, or safety checks. Mock HTTP with
  `httpx.MockTransport` and use `tests/mock_llm_server.py` for end-to-end flows.
- Never commit `.env`, API keys, or generated `data/` files.
- Respect the approval gate: any tool with side effects must be treated as
  write-capable unless its schema/MCP annotation explicitly declares it read-only.
- Keep new MCP config entries cross-platform (use `npx` and `${VAR}` expansion,
  not machine-specific absolute paths).

## Good first issues

- Persistent `/allow` rules across sessions
- Conversation compaction for small-context local models
- Token/cost summary per turn
- Additional MCP transports or OAuth discovery
- More document extractors (Markdown, CSV, EPUB)
