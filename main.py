"""cli-agent — Terminal REPL + raw LLM API + stdio/HTTP MCP + tool loop."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from agent.agent import Agent
from agent.approval import ApprovalGate
from agent.budget import BudgetCap
from agent.docs import ingest, list_docs, register_doc_tools
from agent.history import HistoryStore
from agent.llm import LLMClient
from agent.logging_setup import EventLog, configure_logging
from agent.mcp_http import HttpMCPClient, expand_env
from agent.mcp_raw import StdioMCPClient, format_tool_result
from agent.router import ToolRegistry
from agent.tools.api_tools import register_api_tools

MCPClientLike = StdioMCPClient | HttpMCPClient

ROOT = Path(__file__).resolve().parent
MCP_CONFIG = ROOT / "config" / "mcp.json"

SYSTEM_PROMPT = (
    "You are a general-purpose assistant running inside a command-line tool. "
    "Be concise and direct; format answers for a terminal. "
    "Use the available tools when they help answer the user's request."
)

HELP = """Commands:
  /help                    show this help
  /models                  list models available on the LLM endpoint
  /model <name>            switch model for this session
  /tools                   list tools exposed to the LLM
  /allow <tool>            auto-approve a tool that requires confirmation
  /gate                    show recent approval decisions
  /budget [max_calls]      show or change the session tool-call budget
  /stream [on|off]         toggle streamed LLM output (default: on)
  /mcp servers             list configured MCP servers
  /mcp connect <name>      connect an MCP server (stdio or HTTP) and expose its tools
  /mcp list                list tools on the connected MCP server
  /mcp call <tool> [json]  call a tool directly, bypassing the LLM
  /mcp info                show negotiated protocol era / version
  /mcp disconnect          stop the MCP server and remove its tools
  /ingest <file>           parse a PDF/DOCX/XLSX/HTML/TXT into the doc index
  /docs                    list ingested documents
  /load                    restore the previous session from history.jsonl
  /history                 print the raw message list
  /clear                   reset LLM conversation history
  /exit                    quit
Anything else is sent to the agent (which may call tools on its own)."""


def load_mcp_config() -> dict:
    os.environ.setdefault("CLI_AGENT_PROJECTS_DIR", str(ROOT.parent))
    raw = json.loads(MCP_CONFIG.read_text(encoding="utf-8")).get("mcpServers", {})
    return _expand_config(raw)


def _expand_config(value: Any) -> Any:
    if isinstance(value, str):
        return expand_env(value)
    if isinstance(value, list):
        return [_expand_config(item) for item in value]
    if isinstance(value, dict):
        return {k: _expand_config(v) for k, v in value.items()}
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CLI-first AI assistant (raw APIs + MCP)")
    parser.add_argument("--no-stream", action="store_true", help="disable streamed LLM output")
    parser.add_argument("--log", default=None, help="JSONL event log path (or 0 to disable)")
    args = parser.parse_args(argv)

    log: EventLog = configure_logging(args.log)
    llm = LLMClient()
    gate = ApprovalGate()
    budget = BudgetCap()
    registry = ToolRegistry(gate, budget)
    register_api_tools(registry)
    register_doc_tools(registry)
    agent = Agent(llm, registry, log=log)
    history_store = HistoryStore()
    servers = load_mcp_config()
    history: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
    mcp: MCPClientLike | None = None
    connected_name: str | None = None
    streaming = not args.no_stream

    print(f"cli-agent (Phase 6) | model={llm.model} | endpoint={llm.base_url}")
    print("Type /help for commands, /exit to quit.\n")

    def disconnect() -> None:
        nonlocal mcp, connected_name
        if connected_name:
            registry.unregister_prefix(f"mcp__{connected_name}__")
            log.emit("mcp_disconnect", server=connected_name)
        if mcp is not None:
            mcp.close()
        mcp = None
        connected_name = None

    while True:
        try:
            user = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not user:
            continue

        if user.startswith("/"):
            cmd, _, arg = user.partition(" ")
            parts = arg.split(maxsplit=1)
            sub = parts[0] if parts else ""

            if cmd == "/exit":
                break
            if cmd == "/help":
                print(HELP)
            elif cmd == "/model":
                if sub:
                    llm.model = sub
                    print(f"model -> {llm.model}")
                else:
                    print(f"model = {llm.model} (usage: /model <name>)")
            elif cmd == "/models":
                try:
                    print("\n".join(llm.models()) or "(none)")
                except Exception as exc:
                    print(f"[error] {exc}")
            elif cmd == "/tools":
                print("\n".join(f"  - {n}" for n in registry.names) or "  (no tools registered)")
            elif cmd == "/allow":
                if sub:
                    gate.auto_allow.add(sub)
                    print(f"auto-allowed: {sub}")
                else:
                    print("auto-allow list:", ", ".join(sorted(gate.auto_allow)) or "(empty)")
            elif cmd == "/gate":
                for d in gate.decisions[-10:]:
                    print(f"  {d['tool']}: {d['reason']}")
            elif cmd == "/budget":
                if sub:
                    try:
                        budget.max_calls = int(sub)
                        print(f"budget max_calls -> {budget.max_calls}")
                    except ValueError:
                        print("usage: /budget [integer]")
                else:
                    print(budget.status())
            elif cmd == "/stream":
                if sub in ("on", "1", "true"):
                    streaming = True
                elif sub in ("off", "0", "false"):
                    streaming = False
                print(f"streaming -> {'on' if streaming else 'off'}")
            elif cmd == "/history":
                for msg in history:
                    summary = str(msg.get("content", ""))[:160]
                    calls = msg.get("tool_calls") or []
                    suffix = f" [tool_calls: {[c['function']['name'] for c in calls]}]" if calls else ""
                    print(f"  {msg['role']}: {summary}{suffix}")
            elif cmd == "/clear":
                history = [{"role": "system", "content": SYSTEM_PROMPT}]
                history_store.mark_reset()
                print("history cleared")
            elif cmd == "/ingest":
                if not sub:
                    print("usage: /ingest <file>")
                else:
                    try:
                        stats = ingest(Path(sub))
                        log.emit("doc_ingest", doc=stats["doc"], chunks=stats["chunks"])
                        print(f"ingested {stats['doc']}: {stats['chunks']} chunks / {stats['chars']} chars")
                    except Exception as exc:
                        print(f"[error] {exc}")
            elif cmd == "/docs":
                print("\n".join(f"  - {d}" for d in list_docs()) or "  (none)")
            elif cmd == "/load":
                saved = history_store.load_last_session()
                history = [{"role": "system", "content": SYSTEM_PROMPT}] + saved
                print(f"loaded {len(saved)} messages from {history_store.path}")
            elif cmd == "/mcp":
                if sub == "servers":
                    for name, cfg in servers.items():
                        if "url" in cfg:
                            target = f"{cfg['url']} (http)"
                        else:
                            target = " ".join([cfg["command"], *cfg.get("args", [])]) + " (stdio)"
                        print(f"  {name}: {target}")
                elif sub == "info":
                    if mcp:
                        print(f"era={mcp.era} version={mcp.protocol_version} server={mcp.server_info.get('name')}")
                    else:
                        print("not connected (try /mcp connect <name>)")
                elif sub == "connect":
                    if len(parts) < 2:
                        print("usage: /mcp connect <name>  (try /mcp servers)")
                        continue
                    name = parts[1]
                    if name not in servers:
                        print(f"unknown server: {name}")
                        continue
                    disconnect()
                    cfg = servers[name]
                    try:
                        if "url" in cfg:
                            client: MCPClientLike = HttpMCPClient(
                                cfg["url"], headers=cfg.get("headers")
                            )
                        else:
                            command = cfg["command"]
                            command = [command] if isinstance(command, str) else list(command)
                            client = StdioMCPClient(
                                command + list(cfg.get("args", [])), env=cfg.get("env")
                            )
                        client.start()
                        names = registry.register_mcp(name, client)
                        mcp, connected_name = client, name
                        log.emit(
                            "mcp_connect",
                            server=name,
                            transport="http" if "url" in cfg else "stdio",
                            era=mcp.era,
                            version=mcp.protocol_version,
                            tools=len(names),
                        )
                        print(f"connected to {name}: era={mcp.era} version={mcp.protocol_version}")
                        print(f"  {len(names)} tools exposed to the LLM (/tools)")
                    except Exception as exc:
                        if "client" in locals():
                            client.close()
                        print(f"[error] {exc}")
                elif sub == "list":
                    if mcp is None:
                        print("not connected (try /mcp connect <name>)")
                    else:
                        for tool in mcp.list_tools():
                            print(f"  - {tool['name']}: {tool.get('description', '')[:80]}")
                elif sub == "call":
                    if mcp is None:
                        print("not connected (try /mcp connect <name>)")
                        continue
                    call_parts = parts[1].split(maxsplit=1) if len(parts) > 1 else []
                    if len(call_parts) < 1:
                        print("usage: /mcp call <tool> [json_args]")
                        continue
                    tool_name = call_parts[0]
                    raw_args = call_parts[1] if len(call_parts) > 1 else "{}"
                    try:
                        result = mcp.call_tool(tool_name, json.loads(raw_args))
                        print(format_tool_result(result))
                    except Exception as exc:
                        print(f"[error] {exc}")
                elif sub == "disconnect":
                    disconnect()
                    print("MCP disconnected")
                else:
                    print("usage: /mcp servers|connect|list|call|info|disconnect")
            else:
                print(f"unknown command: {cmd} (try /help)")
            continue

        before = len(history)
        try:
            if streaming:
                print("agent> ", end="", flush=True)
                emitted_delta = False
                for event in agent.run_stream(user, history):
                    if event["type"] == "delta":
                        print(event["text"], end="", flush=True)
                        emitted_delta = True
                    elif event["type"] == "tool":
                        if emitted_delta:
                            print()
                            emitted_delta = False
                        print(f"  [tool {event['name']}: {event['elapsed_ms']}ms]", flush=True)
                    else:
                        if emitted_delta or not event["text"]:
                            print()
                        else:
                            print(event["text"])
            else:
                answer = agent.run(user, history)
                print(f"agent> {answer}")
            for msg in history[before:]:
                history_store.append(msg)
        except Exception as exc:
            del history[before:]
            log.emit("turn_error", error=str(exc))
            print(f"[error] {exc}")

    disconnect()
    llm.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
