"""Local document ingestion + SQLite FTS5 retrieval (no vector DB or embeddings yet)."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DB_PATH = DATA_DIR / "docs.db"
CHUNK_SIZE = 900
OVERLAP = 150


def extract_text(path: Path) -> str:
    """Extract plain text from PDF, DOCX, XLSX, HTML or plain text files."""
    suffix = path.suffix.lower()
    if suffix in {".txt", ".md", ".csv", ".json", ".py", ".log"}:
        return path.read_text(encoding="utf-8", errors="replace")
    if suffix == ".pdf":
        try:
            import pymupdf  # newer PyMuPDF
        except ImportError:
            import fitz as pymupdf  # type: ignore[no-redef]
        with pymupdf.open(path) as doc:
            return "\n\n".join(page.get_text() for page in doc)
    if suffix == ".docx":
        from docx import Document

        doc = Document(path)
        return "\n".join(p.text for p in doc.paragraphs)
    if suffix in {".xlsx", ".xlsm"}:
        from openpyxl import load_workbook

        wb = load_workbook(path, read_only=True, data_only=True)
        lines: list[str] = []
        for ws in wb:
            lines.append(f"## Sheet: {ws.title}")
            for row in ws.iter_rows(values_only=True):
                if any(cell is not None for cell in row):
                    lines.append(" | ".join("" if c is None else str(c) for c in row))
        wb.close()
        return "\n".join(lines)
    if suffix in {".html", ".htm"}:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(path.read_text(encoding="utf-8", errors="replace"), "html.parser")
        for tag in soup(["script", "style"]):
            tag.decompose()
        return soup.get_text("\n", strip=True)
    raise ValueError(f"unsupported file type: {suffix}")


def chunk_text(text: str) -> list[str]:
    text = " ".join(text.split())
    if not text:
        return []
    chunks: list[str] = []
    start = 0
    while start < len(text):
        chunks.append(text[start : start + CHUNK_SIZE])
        if start + CHUNK_SIZE >= len(text):
            break
        start += CHUNK_SIZE - OVERLAP
    return chunks


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS chunks (
            id INTEGER PRIMARY KEY,
            doc TEXT NOT NULL,
            chunk_no INTEGER NOT NULL,
            text TEXT NOT NULL
        );
        CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
            text, content='chunks', content_rowid='id'
        );
        CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
            INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
        END;
        CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
            INSERT INTO chunks_fts(chunks_fts, rowid, text)
                VALUES ('delete', old.id, old.text);
        END;
        """
    )
    return conn


def ingest(path: Path) -> dict[str, Any]:
    text = extract_text(path)
    chunks = chunk_text(text)
    with connect() as conn:
        conn.execute("DELETE FROM chunks WHERE doc = ?", (path.name,))
        conn.executemany(
            "INSERT INTO chunks(doc, chunk_no, text) VALUES (?, ?, ?)",
            [(path.name, i, c) for i, c in enumerate(chunks)],
        )
    return {"doc": path.name, "chunks": len(chunks), "chars": len(text)}


def _fts_query(query: str) -> str:
    """Turn free-form text into a safe FTS5 expression (OR of quoted terms)."""
    words = re.findall(r"\w+", query, flags=re.UNICODE)[:12]
    return " OR ".join(f'"{w}"' for w in words)


def search_docs(query: str, top_k: int = 5) -> list[dict[str, Any]]:
    expr = _fts_query(query)
    if not expr:
        return []
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT c.doc, c.chunk_no, c.text, bm25(chunks_fts) AS rank
            FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid
            WHERE chunks_fts MATCH ?
            ORDER BY rank
            LIMIT ?
            """,
            (expr, min(max(top_k, 1), 20)),
        ).fetchall()
    return [
        {"doc": doc, "chunk": no, "text": text}
        for doc, no, text, _rank in rows
    ]


def list_docs() -> list[str]:
    with connect() as conn:
        return [r[0] for r in conn.execute("SELECT DISTINCT doc FROM chunks ORDER BY doc")]


# --- Tool functions exposed to the LLM ---

def tool_search_docs(args: dict[str, Any]) -> str:
    query = str(args.get("query", "")).strip()
    if not query:
        return "Error: query is required"
    hits = search_docs(query, int(args.get("top_k", 5)))
    if not hits:
        return "(no matching documents; ingest files first with /ingest <path>)"
    return "\n\n".join(
        f"[{h['doc']} chunk {h['chunk']}]\n{h['text']}" for h in hits
    )


def tool_list_docs(_args: dict[str, Any]) -> str:
    docs = list_docs()
    return "\n".join(docs) if docs else "(no documents ingested yet)"


def register_doc_tools(registry: Any) -> None:
    registry.register(
        "local__search_docs",
        "Search ingested documents (PDF/DOCX/XLSX/HTML/TXT) using keyword/ BM25 retrieval.",
        {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Keywords or question to search for"},
                "top_k": {"type": "integer", "description": "Max chunks to return", "default": 5},
            },
            "required": ["query"],
        },
        tool_search_docs,
        read_only=True,
    )
    registry.register(
        "local__list_docs",
        "List documents currently ingested into the local knowledge base.",
        {"type": "object", "properties": {}},
        tool_list_docs,
        read_only=True,
    )
