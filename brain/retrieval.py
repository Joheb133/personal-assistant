"""Offline, passage-level hybrid recall. Run as a module to provision model files."""

import hashlib
import os
import re
import sqlite3
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path
from urllib.request import urlopen

REVISION = "bf8b056651a2c21b8d2565580b8569da283cab23"
MODEL = f"minishlab/potion-base-8M@{REVISION}:mean-l2-v1"
CHUNKER = "paragraph-900-v1"
CHECKSUMS = {
    "tokenizer.json": "e67e803f624fb4d67dea1c730d06e1067e1b14d830e2c2202569e3ef0f70bb50",
    "model.safetensors": "f65d0f325faadc1e121c319e2faa41170d3fa07d8c89abd48ca5358d9a223de2",
}


def _directory():
    return Path(
        os.getenv(
            "AI_TEACHER_EMBEDDINGS_PATH",
            Path(__file__).resolve().parents[1] / "data" / "embeddings",
        )
    )


def install():
    """Only explicit setup touches the network. The model is pinned and verified."""
    for name, digest in CHECKSUMS.items():
        dest = _directory() / name
        if dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest() == digest:
            continue
        url = (
            f"https://huggingface.co/minishlab/potion-base-8M/resolve/{REVISION}/{name}"
        )
        with urlopen(url, timeout=90) as response:
            data = response.read(40_000_000)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"Unexpected digest for {name}")
        _write_binary(dest, data)


def _write_binary(dest, data):
    from tempfile import NamedTemporaryFile

    dest.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=dest.parent, delete=False) as tmp:
        tmp.write(data)
    try:
        os.replace(tmp.name, dest)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


@lru_cache(maxsize=1)
def _load(directory, mtimes):
    import numpy as np
    from safetensors.numpy import load
    from tokenizers import Tokenizer

    blobs = {}
    for name, digest in CHECKSUMS.items():
        data = (directory / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"Unexpected digest for {name}")
        blobs[name] = data
    tokenizer = Tokenizer.from_str(blobs["tokenizer.json"].decode())
    weights = load(blobs["model.safetensors"])["embeddings"]

    def encode(text):
        ids = tokenizer.encode(text, add_special_tokens=False).ids
        if not ids:
            return bytes(256 * 4)
        vector = weights[ids].mean(axis=0)
        return (vector / (np.linalg.norm(vector) or 1.0)).astype("<f4").tobytes()

    return encode


def _model(conn):
    if os.getenv("AI_TEACHER_EMBEDDINGS", "").lower() in {"off", "0", "false"}:
        return None, "Local embeddings disabled."
    try:
        directory = _directory()
        encode = _load(
            directory, tuple((directory / f).stat().st_mtime_ns for f in CHECKSUMS)
        )
        try:
            conn.execute("SELECT vec_version()")
        except sqlite3.OperationalError:
            import sqlite_vec

            conn.enable_load_extension(True)
            try:
                sqlite_vec.load(conn)
            finally:
                conn.enable_load_extension(False)
        return encode, None
    except (ImportError, OSError, AttributeError, ValueError, sqlite3.Error) as exc:
        return (
            None,
            f"Local embeddings unavailable ({type(exc).__name__}). Install the semantic extra and run python -m brain.retrieval.",
        )


def init(conn):
    # Page in vectors through the OS cache when SQLite permits memory mapping.
    conn.execute("PRAGMA mmap_size=536870912")
    for statement in (
        """CREATE TABLE IF NOT EXISTS passages (
          id INTEGER PRIMARY KEY, ref TEXT, locator TEXT, pos INTEGER, text TEXT, title TEXT,
          UNIQUE(ref,locator))""",
        "CREATE VIRTUAL TABLE IF NOT EXISTS passage_fts USING fts5(title, text, tokenize='porter unicode61')",
        "CREATE TABLE IF NOT EXISTS passage_vectors(id INTEGER PRIMARY KEY, embedding BLOB)",
        "CREATE TABLE IF NOT EXISTS passage_pending(id INTEGER PRIMARY KEY)",
        "CREATE TABLE IF NOT EXISTS retrieval_version(model TEXT, chunker TEXT)",
        "CREATE INDEX IF NOT EXISTS document_date ON documents(captured_at DESC, ref)",
    ):
        conn.execute(statement)
    if (
        sqlite3.sqlite_version_info >= (3, 42, 0)
        and not conn.execute(
            "SELECT 1 FROM passage_fts_config WHERE k='secure-delete' AND v=1"
        ).fetchone()
    ):
        conn.execute(
            "INSERT INTO passage_fts(passage_fts,rank) VALUES('secure-delete',1)"
        )
    row = conn.execute("SELECT model,chunker FROM retrieval_version").fetchone()
    if row and tuple(row) == (MODEL, CHUNKER):
        return
    if row and row[1] != CHUNKER:
        clear(conn)
        for ref, title, body in conn.execute("SELECT ref,title,body FROM documents"):
            upsert(conn, ref, title, body)
    conn.execute("DELETE FROM passage_vectors")
    conn.execute("INSERT OR IGNORE INTO passage_pending SELECT id FROM passages")
    conn.execute("DELETE FROM retrieval_version")
    conn.execute("INSERT INTO retrieval_version VALUES(?,?)", (MODEL, CHUNKER))


def clear(conn):
    for table in ("passage_fts", "passages", "passage_vectors", "passage_pending"):
        conn.execute(f"DELETE FROM {table}")


def _discard(conn, key):
    conn.execute("DELETE FROM passage_fts WHERE rowid=?", (key,))
    conn.execute("DELETE FROM passage_vectors WHERE id=?", (key,))
    conn.execute("DELETE FROM passage_pending WHERE id=?", (key,))
    conn.execute("DELETE FROM passages WHERE id=?", (key,))


def remove(conn, ref):
    for (key,) in conn.execute(
        "SELECT id FROM passages WHERE ref=?", (ref,)
    ).fetchall():
        _discard(conn, key)


def _chunks(title, body):
    # Content-derived locators survive unrelated paragraph insertions.
    seen = defaultdict(int)
    for paragraph in re.split(r"\n[ \t]*\n+", body.strip()):
        for start in range(0, max(1, len(paragraph)), 900):
            text = paragraph[start : start + 900]
            digest = hashlib.sha256((title + "\0" + text).encode()).hexdigest()
            seen[digest] += 1
            yield f"{digest}-{seen[digest]}", text


def upsert(conn, ref, title, body):
    old = {
        loc: (key, pos)
        for loc, key, pos in conn.execute(
            "SELECT locator,id,pos FROM passages WHERE ref=?", (ref,)
        )
    }
    for pos, (loc, text) in enumerate(_chunks(title, body)):
        if loc in old:
            key, previous = old.pop(loc)
            if pos != previous:
                conn.execute("UPDATE passages SET pos=? WHERE id=?", (pos, key))
            continue
        key = conn.execute(
            "INSERT INTO passages(ref,locator,pos,text,title) VALUES(?,?,?,?,?)",
            (ref, loc, pos, text, title[:300]),
        ).lastrowid
        conn.execute(
            "INSERT INTO passage_fts(rowid,title,text) VALUES(?,?,?)",
            (key, title[:300], text),
        )
        conn.execute("INSERT INTO passage_pending VALUES(?)", (key,))
    for key, _ in old.values():
        _discard(conn, key)


def _embed(conn, encode, *, complete=True):
    while batch := conn.execute(
        """SELECT id,title,text FROM passage_pending JOIN passages USING(id) LIMIT 512"""
    ).fetchall():
        conn.executemany(
            "INSERT OR REPLACE INTO passage_vectors VALUES(?,?)",
            ((key, encode(title + "\n" + text)) for key, title, text in batch),
        )
        conn.executemany(
            "DELETE FROM passage_pending WHERE id=?", ((r[0],) for r in batch)
        )
        if not complete:
            return


def flush(conn):
    encode, warning = _model(conn)
    if encode:
        _embed(conn, encode)
    return warning


# Common English request words alone cannot justify sending stored material.
_RECALL_FRAMING = {
    "again",
    "am",
    "any",
    "anything",
    "ask",
    "asked",
    "been",
    "before",
    "being",
    "can",
    "cannot",
    "could",
    "did",
    "discuss",
    "discussed",
    "do",
    "does",
    "earlier",
    "else",
    "ever",
    "find",
    "got",
    "has",
    "have",
    "he",
    "her",
    "him",
    "his",
    "how",
    "its",
    "knew",
    "know",
    "known",
    "look",
    "may",
    "mention",
    "mentioned",
    "might",
    "must",
    "not",
    "note",
    "notes",
    "other",
    "our",
    "please",
    "previously",
    "recall",
    "regarding",
    "remind",
    "said",
    "save",
    "saved",
    "say",
    "search",
    "shall",
    "she",
    "should",
    "show",
    "speak",
    "spoke",
    "spoken",
    "sure",
    "talk",
    "talked",
    "tell",
    "their",
    "them",
    "there",
    "these",
    "they",
    "those",
    "told",
    "up",
    "us",
    "we",
    "were",
    "when",
    "which",
    "who",
    "why",
    "will",
    "would",
    "write",
    "written",
    "wrote",
    "you",
    "your",
}
_APOSTROPHES = str.maketrans("’‘ʼ＇", "''''")


def _terms(query, *, subject_only=False):
    query = query.lower()
    if subject_only:
        # Match both sides of standalone recall the same way. Keep names like
        # O'Reilly whole and never turn a possessive or contraction into a hit.
        query = query.translate(_APOSTROPHES)
        query = re.sub(r"\b(?:can|won|shan|ain)'t(?:'ve)?\b", " ", query)
        query = re.sub(r"(?<=\w)(?:n't|'(?:d|ll|m|re|s|ve))\b", "", query)
        query = re.sub(r"\b(?:last\s+time|so\s+far)\b", " ", query)
        tokens = re.findall(r"\w+(?:'\w+)*", query)
    else:
        tokens = re.findall(r"\w+", query)
    words = list(dict.fromkeys(tokens))[:48]
    stop = {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "by",
        "for",
        "from",
        "had",
        "i",
        "in",
        "is",
        "it",
        "me",
        "my",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "was",
        "what",
        "where",
        "with",
    }
    content = [word for word in words if word not in stop]
    if subject_only or len(content) >= 5:
        # Spoken recall often includes uncertainty and self-corrections.
        fillers = {
            "think",
            "about",
            "something",
            "wanted",
            "remember",
            "maybe",
            "involving",
        }
        if subject_only:
            return [w for w in content if w not in fillers and w not in _RECALL_FRAMING]
        return [word for word in content if word not in fillers] or content
    return content or words


def _query_vector(conn, raw):
    """Discount shared boilerplate in repetitive collections.

    Estimate the common direction from a bounded sample. Keep the unmodified
    query for small or varied indices and for searches about that direction.
    """
    import numpy as np

    sample = conn.execute(
        "SELECT embedding FROM passage_vectors ORDER BY id LIMIT 256"
    ).fetchall()
    if len(sample) < 256:
        return raw
    center = (
        np.frombuffer(b"".join(row[0] for row in sample), dtype="<f4")
        .reshape(256, -1)
        .mean(axis=0)
    )
    norm = np.linalg.norm(center)
    if norm < 0.5:
        return raw
    center /= norm
    query = np.frombuffer(raw, dtype="<f4")
    overlap = np.dot(query, center)
    if not 0 < overlap < 0.25:
        return raw
    adjusted = query - overlap * center
    return (adjusted / np.linalg.norm(adjusted)).astype("<f4").tobytes()


def search(
    conn,
    query,
    limit=8,
    kind=None,
    vault=None,
    offset=0,
    since=None,
    until=None,
    status=None,
    *,
    lexical_only=False,
):
    """Combine exact terms, vector similarity and explicit links. Filter before ranking."""
    query = (query or "").strip()[:2000]
    offset, limit = max(0, min(5000, offset)), max(0, min(limit, 50))
    terms = _terms(query)
    clauses, values = [], []
    for field, op, value in (
        ("kind", "=", kind),
        ("vault", "=", vault),
        ("status", "=", status),
        ("captured_at", ">=", since),
        ("captured_at", "<=", until),
    ):
        if value is not None:
            clauses.append(f"d.{field}{op}?")
            values.append(
                value + "T23:59:59.999999Z"
                if op == "<=" and len(value) == 10
                else value
            )
    where = " AND ".join(clauses) or "1"
    encode, warning = (None, None) if lexical_only else _model(conn)
    response = {
        "results": [],
        "semantic": bool(encode),
        "warnings": [warning] if warning else [],
    }
    cols = "d.ref,substr(d.title,1,300) AS title,d.kind,d.vault,d.status,d.captured_at"
    if query and not terms:
        return response
    if not terms:
        for row in conn.execute(
            f"""SELECT {cols},substr(d.body,1,400) AS excerpt
              FROM documents d WHERE {where} ORDER BY d.captured_at DESC,d.ref LIMIT ? OFFSET ?""",
            (*values, limit, offset),
        ):
            response["results"].append(dict(row, reasons=["recent"], locator=None))
        return response

    candidates = {}
    scores = defaultdict(float)

    def add(row, reason, score):
        ref = row["ref"]
        if ref not in candidates:
            candidates[ref] = dict(row, reasons=[])
        if reason not in candidates[ref]["reasons"]:
            candidates[ref]["reasons"].append(reason)
            scores[ref] += score

    size = max(32, (limit + offset) * 3)
    expr = " OR ".join(f'"{term}"' for term in terms)
    joins = "JOIN passages p ON p.id=passage_fts.rowid JOIN documents d ON d.ref=p.ref"
    for rank, row in enumerate(
        conn.execute(
            f"""SELECT {cols},p.locator,
            snippet(passage_fts,1,'','','…',46) AS excerpt
            FROM passage_fts {joins} WHERE passage_fts MATCH ? AND {where}
            ORDER BY bm25(passage_fts,2,1) LIMIT ?""",
            (expr, *values, size),
        )
    ):
        # A match on one common word should not dominate a multi-term query.
        words = set(re.findall(r"\w+", (row["title"] + " " + row["excerpt"]).lower()))
        coverage = len(words.intersection(terms)) / len(terms)
        add(row, "keyword", (0.25 + 0.75 * coverage) / (1 + rank / 10))

    if encode:
        _embed(conn, encode, complete=False)
        if conn.execute("SELECT 1 FROM passage_pending LIMIT 1").fetchone():
            response["warnings"].append(
                "Semantic indexing in progress. Keyword search covers all documents."
            )
        # Restrict before top-k when filtered. Otherwise join only the top-k hits.
        selected = """SELECT id,vec_distance_l2(embedding,?) AS dist FROM passage_vectors
                       ORDER BY dist LIMIT ?"""
        if clauses:
            selected = f"""SELECT v.id,vec_distance_l2(v.embedding,?) AS dist
                     FROM passage_vectors v JOIN passages p ON p.id=v.id
                     JOIN documents d ON d.ref=p.ref WHERE {where} ORDER BY dist LIMIT ?"""
        for rank, row in enumerate(
            conn.execute(
                f"""SELECT {cols},p.locator,substr(p.text,1,400) AS excerpt,s.dist
                FROM ({selected}) s JOIN passages p USING(id) JOIN documents d ON d.ref=p.ref
                ORDER BY s.dist""",
                (_query_vector(conn, encode(query)), *values, size),
            )
        ):
            cosine = 1 - row["dist"] ** 2 / 2
            if cosine >= 0.18 and row["dist"] != 1:
                add(row, "semantic", (0.50 + cosine) / (1 + rank / 12))

    # A title is evidence about the entire document. Count it just once
    # regardless of how many paragraphs the note contains.
    matches = {
        ref: set(re.findall(r"\w+", hit["title"].lower())).intersection(terms)
        for ref, hit in candidates.items()
    }
    frequency = Counter(word for words in matches.values() for word in words)
    for ref, words in matches.items():
        scores[ref] += min(0.6, sum(0.45 / frequency[word] for word in words))

    for ref in sorted(scores, key=scores.get, reverse=True)[:4]:
        for row in conn.execute(
            f"""SELECT {cols},substr(d.body,1,400) AS excerpt,NULL AS locator
                FROM documents d WHERE d.ref IN (
                    SELECT dst FROM links WHERE src=? UNION SELECT src FROM links WHERE dst=?)
                    AND {where} ORDER BY d.ref LIMIT 8""",
            (ref, ref, *values),
        ):
            add(row, "linked", 0.15)

    for ref in sorted(scores, key=lambda x: (-scores[x], x))[offset : offset + limit]:
        result = candidates[ref]
        result.pop("dist", None)
        result["excerpt"] = result["excerpt"][:500]
        response["results"].append(result)
    return response


if __name__ == "__main__":
    install()
    print(f"Installed {MODEL} in {_directory()}")
