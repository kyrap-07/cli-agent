"""Hand-rolled MCP client over Streamable HTTP (2026-07-28 + legacy fallback).

Modern spec notes:
  - single POST endpoint (/mcp), no handshake or Mcp-Session-Id
  - headers: MCP-Protocol-Version, Mcp-Method, Mcp-Name, Accept: json + SSE
  - _meta carries protocolVersion, clientInfo, clientCapabilities
  - response is either application/json or text/event-stream (SSE)
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

import httpx

from agent.mcp_raw import (
    CLIENT_INFO,
    LEGACY_VERSION,
    META_PREFIX,
    MODERN_VERSION,
    MCPError,
)


class LegacyServerError(Exception):
    """Raised when a 400 response has no modern JSON-RPC error body."""


def expand_env(value: str) -> str:
    """Replace ${VAR} in config values with environment variables."""
    return re.sub(
        r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}",
        lambda m: os.getenv(m.group(1), ""),
        value,
    )


class HttpMCPClient:
    def __init__(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.url = url
        self.extra_headers = {k: expand_env(v) for k, v in (headers or {}).items()}
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(timeout=60.0)
        self.era = ""
        self.protocol_version = ""
        self.server_info: dict[str, Any] = {}
        self._session_id: str | None = None
        self._next_id = 1

    def _meta(self, version: str) -> dict[str, Any]:
        return {
            f"{META_PREFIX}protocolVersion": version,
            f"{META_PREFIX}clientInfo": CLIENT_INFO,
            f"{META_PREFIX}clientCapabilities": {},
        }

    @staticmethod
    def _parse_response(response: httpx.Response, expected_id: int | str) -> dict[str, Any]:
        content_type = response.headers.get("content-type", "")
        if "text/event-stream" in content_type:
            data_lines: list[str] = []
            for line in response.text.splitlines():
                if line.startswith(":"):  # keepalive comment
                    continue
                if line.startswith("data:"):
                    data_lines.append(line[5:].strip())
                elif not line and data_lines:
                    payload = "\n".join(data_lines)
                    data_lines = []
                    msg = json.loads(payload)
                    if msg.get("id") == expected_id:
                        break
                    # ignore progress / log notifications
            else:
                if data_lines:
                    msg = json.loads("\n".join(data_lines))
                else:
                    raise ConnectionError("SSE stream ended without a response")
        else:
            msg = response.json()

        if "error" in msg:
            err = msg["error"]
            raise MCPError(err["code"], err["message"], err.get("data"))
        return msg.get("result", {})

    def request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        tolerate_400: bool = False,
    ) -> dict[str, Any]:
        rid = self._next_id
        self._next_id += 1
        params = dict(params or {})
        if self.era == "modern":
            params["_meta"] = self._meta(self.protocol_version)

        headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
            **self.extra_headers,
        }
        if self.era == "modern" or method == "server/discover":
            headers["MCP-Protocol-Version"] = self.protocol_version or MODERN_VERSION
        headers["Mcp-Method"] = method
        name = params.get("name") or params.get("uri")
        if name:
            headers["Mcp-Name"] = str(name)
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id

        body: dict[str, Any] = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params:
            body["params"] = params

        response = self._client.post(self.url, headers=headers, json=body)
        if response.status_code == 400:
            try:
                error = response.json().get("error", {})
            except ValueError:
                error = {}
            code = error.get("code")
            if code == -32022 and isinstance(error.get("data"), dict):
                supported = error["data"].get("supported", [])
                if supported:
                    self.protocol_version = supported[0]
                    return self.request(
                        method,
                        params={k: v for k, v in params.items() if k != "_meta"},
                        tolerate_400=tolerate_400,
                    )
            if tolerate_400:
                if isinstance(code, int):
                    raise MCPError(code, error.get("message", ""), error.get("data"))
                raise LegacyServerError(response.text)
        response.raise_for_status()
        if sid := response.headers.get("Mcp-Session-Id"):
            self._session_id = sid
        return self._parse_response(response, rid)

    def _legacy_init(self) -> None:
        result = self.request(
            "initialize",
            {
                "protocolVersion": LEGACY_VERSION,
                "capabilities": {},
                "clientInfo": CLIENT_INFO,
            },
        )
        self.era = "legacy"
        self.protocol_version = result.get("protocolVersion", LEGACY_VERSION)
        self.server_info = result.get("serverInfo", {})

    def start(self) -> None:
        version = MODERN_VERSION
        try:
            result = self.request(
                "server/discover",
                {"_meta": self._meta(version)},
                tolerate_400=True,
            )
        except LegacyServerError:
            self._legacy_init()
            return
        except MCPError as exc:
            if exc.code == -32022 and isinstance(exc.data, dict):
                supported = [
                    v for v in exc.data.get("supported", [])
                    if v.startswith("2026-") or v.startswith("2027-")
                ]
                if not supported:
                    raise
                self.protocol_version = supported[0]
                result = self.request(
                    "server/discover",
                    {"_meta": self._meta(self.protocol_version)},
                    tolerate_400=True,
                )
            else:
                self._legacy_init()
                return

        self.era = "modern"
        self.protocol_version = self.protocol_version or version
        self.server_info = result.get("_meta", {}).get(f"{META_PREFIX}serverInfo", {})

    def list_tools(self) -> list[dict[str, Any]]:
        return self.request("tools/list", {}).get("tools", [])

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.request("tools/call", {"name": name, "arguments": arguments or {}})

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> HttpMCPClient:
        self.start()
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()
