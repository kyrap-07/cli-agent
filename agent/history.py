"""Append-only JSONL chat history so sessions survive restarts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
HISTORY_PATH = DATA_DIR / "history.jsonl"


class HistoryStore:
    def __init__(self, path: Path = HISTORY_PATH) -> None:
        self.path = path

    def append(self, message: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(message, ensure_ascii=False) + "\n")

    def mark_reset(self) -> None:
        self.append({"type": "reset"})

    def load_last_session(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        messages: list[dict[str, Any]] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            record = json.loads(line)
            if record.get("type") == "reset":
                messages = []
            else:
                messages.append(record)
        return messages
