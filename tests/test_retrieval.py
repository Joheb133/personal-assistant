import sqlite3

import pytest

from brain import retrieval
from scripts.benchmark import LABELS, SCHEMA


@pytest.fixture
def db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    conn.execute("BEGIN")
    retrieval.init(conn)
    try:
        yield conn
    finally:
        assert conn.in_transaction, "Engine unexpectedly committed caller transaction"
        conn.close()


def add(
    db, ref, title, body, kind="idea", vault="main", captured="2026-12-26T14:00:00Z"
):
    db.execute(
        "INSERT OR REPLACE INTO documents(ref,title,body,kind,vault,status,captured_at) VALUES(?,?,?,?,?,'new',?)",
        (ref, title, body, kind, vault, captured),
    )
    retrieval.upsert(db, ref, title, body)


def test_offline_links_and_filters(db, monkeypatch, tmp_path):
    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS_PATH", str(tmp_path))

    def no_network(*args):
        pytest.fail("Retrieval must not access the network")

    monkeypatch.setattr(retrieval, "urlopen", no_network)
    add(db, "a", "Aristotle", "On friendship.", kind="quote")
    add(db, "b", "Other", "Found this book.", vault="legacy")
    db.execute("INSERT INTO links VALUES ('b','a')")
    result = retrieval.search(db, 'Aristotle"')
    assert result["warnings"] and not result["semantic"]
    assert [r["ref"] for r in result["results"]] == ["a", "b"]
    assert result["results"][1]["reasons"] == ["linked"]
    assert (
        len(
            retrieval.search(
                db,
                "Aristotle",
                kind="quote",
                vault="main",
                status="new",
                until="2026-12-26",
            )["results"]
        )
        == 1
    )
    assert not retrieval.search(db, "Aristotle", since="2027")["results"]
    assert not retrieval.search(db, "***")["results"]
    assert retrieval.search(db, "", offset=1)["results"][0]["ref"] == "b"
    retrieval.clear(db)
    assert not retrieval.search(db, "Aristotle")["results"]


def test_incremental_reorder_edit_and_removal(db, monkeypatch):
    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    add(db, "a", "Games", "Penguin\n\nSnow\n\nSnow")
    db.execute("DELETE FROM passage_pending")
    loc = retrieval.search(db, "snow")["results"][0]["locator"]
    add(db, "a", "Games", "Snow\n\nSnow\n\nSeals")
    assert db.execute("SELECT COUNT(*) FROM passage_pending").fetchone()[0] == 1
    hits = retrieval.search(db, "snow")["results"]
    assert len(hits) == 1 and hits[0]["locator"] == loc
    assert not retrieval.search(db, "penguin")["results"]
    retrieval.remove(db, "a")
    assert not retrieval.search(db, "snow")["results"]
    for table in ("passages", "passage_pending", "passage_fts", "passage_vectors"):
        assert not db.execute(f"SELECT 1 FROM {table}").fetchone()


def test_version_and_chunker_change(db):
    add(db, "a", "Trip", "Mountain")
    db.execute("UPDATE retrieval_version SET model='different'")
    db.execute("INSERT INTO passage_vectors VALUES(1, X'00')")
    db.execute("DELETE FROM passage_pending")
    retrieval.init(db)
    assert db.execute("SELECT COUNT(*) FROM passage_pending").fetchone()[0] == 1
    assert not db.execute("SELECT 1 FROM passage_vectors").fetchone()
    db.execute("UPDATE retrieval_version SET chunker='different'")
    db.execute("UPDATE documents SET body='Field'")
    retrieval.init(db)
    assert db.execute("SELECT text FROM passages").fetchone()[0] == "Field"


def test_real_local_paraphrase_and_filtering(db, monkeypatch):
    monkeypatch.delenv("AI_TEACHER_EMBEDDINGS", raising=False)
    if not (retrieval._directory() / "model.safetensors").exists():
        pytest.skip("Optional semantic model has not been installed")
    pytest.importorskip("sqlite_vec")
    query, title, body = LABELS[0]
    add(db, "a", title, body, vault="legacy")
    add(db, "b", "Backpacking", "Expedition through the hills")
    add(db, "c", "Woodwork", "Furniture polish and wood stain")
    assert retrieval.flush(db) is None
    result = retrieval.search(db, query)
    assert result["semantic"]
    assert result["results"][0]["ref"] == "a"
    assert result["results"][0]["reasons"] == ["semantic"]
    assert "a" not in [
        r["ref"] for r in retrieval.search(db, query, vault="main")["results"]
    ]
    retrieval.remove(db, "a")
    assert "a" not in [r["ref"] for r in retrieval.search(db, query)["results"]]


def test_partial_vector_build_keeps_lexical_available(db, monkeypatch):
    def offline_model(conn):
        conn.create_function("vec_distance_l2", 2, lambda x, y: 1.4)
        return (lambda text: bytes(256 * 4)), None

    pytest.importorskip("numpy")
    monkeypatch.setattr(retrieval, "_model", offline_model)
    for i in range(512):
        add(db, str(i), "Other", "Body")
    add(db, "last", "Platypus", "Mammal")
    result = retrieval.search(db, "Platypus")
    assert result["warnings"]
    assert result["results"][0]["ref"] == "last"
    assert db.execute("SELECT COUNT(*) FROM passage_pending").fetchone()[0] == 1
    assert not retrieval.search(db, "Platypus")["warnings"]
