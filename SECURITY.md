# Security Policy

## Scope

`cli-agent` is a learning project: a CLI assistant that calls an OpenAI-compatible
LLM and executes external tools over raw HTTP APIs and MCP. It is designed for
local experimentation, not as a hardened production runtime.

## Reporting a vulnerability

Please open a private security advisory on GitHub rather than a public issue. Include:

- what check is bypassed or weakened
- reproduction steps
- suggested fix (if you have one)

I'll try to respond within a few days.

## Safety model

- **Approval gate**: read-only tools run freely; write-capable tools require `y/N`
  confirmation unless explicitly auto-allowed via `/allow <tool>`.
- **Tool budget**: `/budget` caps total tool calls and per-tool calls per session.
- **Secret redaction**: JSONL event logs redact tokens/keys before writing.
- **Host allowlisting**: `api__github_get` only accepts GitHub API paths.

## Things to keep in mind

- **MCP stdio servers are arbitrary local processes.** Only connect to servers
  you trust, and review `config/mcp.json` before running `/mcp connect`.
- **LLM tool calls are untrusted instructions.** Prompt injection from web pages,
  documents, or MCP tool results can influence subsequent tool calls — keep the
  approval gate enabled for anything with side effects.
- **Secrets in config**: use `${VAR}` placeholders (for example
  `Bearer ${GITHUB_TOKEN}`) instead of literal credentials in `config/mcp.json`.
- Never commit `.env`; event logs and history under `data/` are gitignored.
