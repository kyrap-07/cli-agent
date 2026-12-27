"""Structured JSONL event logging for the CLI agent (no external deps)."""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PATH = ROOT / "data" / "logs" / "agent.jsonl"
SECRET_KEY = re.compile(r"(token|api_key|apikey|secret|password|authorization)", re.I)
LEVELS = {"debug": 10, "info": 20, "warn": 30, "error": 40}


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: ("[redacted]" if SECRET_KEY.search(str(k)) else _redact(v))
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_redact(v) for v in value]
    return value


class EventLog:
    def __init__(
        self,
        path: str | Path | None = None,
        *,
        level: str = "info",
        enabled: bool = True,
    ) -> None:
        configured = os.getenv("CLI_AGENT_LOG", str(DEFAULT_PATH)) if path is None else path
        self.enabled = enabled and str(configured) != "0"
        self.path = Path(configured)
        self.level = LEVELS.get(os.getenv("CLI_AGENT_LOG_LEVEL", level).lower(), 20)
        self._lock = threading.Lock()
        self._stderr = os.getenv("CLI_AGENT_LOG_STDERR", "0") == "1"

    def emit(self, event: str, level: str = "info", **fields: Any) -> None:
        if not self.enabled or LEVELS.get(level, 20) < self.level:
            return
        record = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "level": level,
            "event": event,
            **_redact(fields),
        }
        line = json.dumps(record, ensure_ascii=False, default=str)
        with self._lock:
            if self.path != Path("0"):
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(line + "\n")
            if self._stderr:
                print(line, file=__import__("sys").stderr, flush=True)


_log: EventLog | None = None


def get_log() -> EventLog:
    global _log
    if _log is None:
        _log = EventLog()
    return _log


def configure_logging(path: str | Path | None = None, *, level: str = "info") -> EventLog:
    global _log
    _log = EventLog(path, level=level)
    return _log
