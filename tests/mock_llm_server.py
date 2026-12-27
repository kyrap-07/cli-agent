"""Tiny local OpenAI-compatible server for learning / offline end-to-end testing.

Run:  py -3.14 tests/mock_llm_server.py --port 8765
Then: set LLM_BASE_URL=http://127.0.0.1:8765/v1 in .env

It responds with exactly one tool call (choosing the first available tool), then
a final answer containing the tool result. Useful for inspecting the raw HTTP
JSON-RPC-style payloads your CLI sends without paying for an LLM.
"""

from __future__ import annotations

import argparse
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL = "mock-tool-model"


class Handler(BaseHTTPRequestHandler):
    def _send(self, payload: dict) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_stream(self, message: dict) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        chunks: list[dict] = []
        if message.get("tool_calls"):
            for i, call in enumerate(message["tool_calls"]):
                fn = call["function"]
                chunks.append({"delta": {"tool_calls": [{"index": i, "id": call["id"], "function": {"name": fn["name"], "arguments": fn["arguments"]}}]}})
        else:
            text = message.get("content") or ""
            for i in range(0, len(text), 8):
                chunks.append({"delta": {"content": text[i : i + 8]}})
        for chunk in chunks:
            line = json.dumps({"model": MODEL, "choices": [{"index": 0, "delta": chunk["delta"]}]})
            self.wfile.write(f"data: {line}\n\n".encode("utf-8"))
            self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()

    def log_message(self, *_args) -> None:
        pass

    def do_GET(self) -> None:
        if self.path.rstrip("/").endswith("/models"):
            self._send({"data": [{"id": MODEL}]})
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        if not self.path.rstrip("/").endswith("/chat/completions"):
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length))
        messages = body.get("messages", [])
        tools = body.get("tools", [])
        tool_results = [m for m in messages if m.get("role") == "tool"]

        if tools and not tool_results:
            target = os.getenv("MOCK_TOOL")
            chosen = next(
                (t for t in tools if t["function"]["name"] == target), None
            ) if target else None
            fn = (chosen or tools[0])["function"]
            name = fn["name"]
            if "search_docs" in name:
                args = {"query": "mcp"}
            elif "search_web" in name:
                args = {"query": "MCP specification"}
            elif "github_get" in name:
                args = {"path": "/repos/modelcontextprotocol/servers"}
            else:
                args = {}
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_mock_1",
                        "type": "function",
                        "function": {"name": name, "arguments": json.dumps(args)},
                    }
                ],
            }
        else:
            last = tool_results[-1]["content"] if tool_results else "(no tool used)"
            message = {
                "role": "assistant",
                "content": f"Mock answer. Last tool result:\n{last[:300]}",
            }

        if body.get("stream"):
            self._send_stream(message)
            return
        self._send(
            {
                "model": MODEL,
                "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            }
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"mock LLM server on http://127.0.0.1:{args.port}/v1", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
