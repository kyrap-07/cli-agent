"""Phase 4 tests — document chunking, FTS5 retrieval, JSONL history."""

from agent import docs
from agent.history import HistoryStore


def test_chunk_text_overlap():
    chunks = docs.chunk_text("0123456789" * 200)
    assert len(chunks) > 1
    assert chunks[0][-docs.OVERLAP:] == chunks[1][:docs.OVERLAP]


def test_ingest_and_search(tmp_path, monkeypatch):
    monkeypatch.setattr(docs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(docs, "DB_PATH", tmp_path / "docs.db")
    path = tmp_path / "notes.txt"
    path.write_text(
        "MCP uses JSON-RPC 2.0. " + "Padding words here. " * 60 + "Streamable HTTP is another transport.",
        encoding="utf-8",
    )
    stats = docs.ingest(path)
    assert stats["doc"] == "notes.txt"
    assert stats["chunks"] >= 2

    hits = docs.search_docs("Streamable HTTP transport", top_k=3)
    assert hits and hits[0]["doc"] == "notes.txt"
    assert "Streamable HTTP" in hits[0]["text"]
    assert docs.list_docs() == ["notes.txt"]

    # free-form punctuation must not break FTS5 syntax
    assert isinstance(docs.search_docs('"quoted" OR broken: (('), list)


def test_history_store_roundtrip(tmp_path):
    store = HistoryStore(tmp_path / "history.jsonl")
    store.append({"role": "user", "content": "first"})
    store.append({"role": "assistant", "content": "reply"})
    assert store.load_last_session() == [
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "reply"},
    ]
    store.mark_reset()
    store.append({"role": "user", "content": "second"})
    assert store.load_last_session() == [{"role": "user", "content": "second"}]
