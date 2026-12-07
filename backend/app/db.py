"""SQLite persistence: collections, source documents, chunks (with embeddings) and ingest jobs."""
import json
import sqlite3
import time
from contextlib import contextmanager

import numpy as np

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS collections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    collection_id INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    UNIQUE (collection_id, url)
);
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    collection_id INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    heading TEXT NOT NULL,
    text TEXT NOT NULL,
    embedding BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chunks_collection ON chunks(collection_id);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    collection_id INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    source TEXT NOT NULL,
    status TEXT NOT NULL,          -- queued | running | done | failed
    pages_done INTEGER NOT NULL DEFAULT 0,
    chunks_done INTEGER NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
"""


def connect() -> sqlite3.Connection:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


@contextmanager
def session():
    conn = connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init() -> None:
    with session() as conn:
        conn.executescript(SCHEMA)


# ---------- collections ----------

def create_collection(name: str) -> dict:
    with session() as conn:
        cur = conn.execute("INSERT INTO collections (name, created_at) VALUES (?, ?)", (name, time.time()))
        return {"id": cur.lastrowid, "name": name}


def list_collections() -> list[dict]:
    with session() as conn:
        rows = conn.execute(
            """SELECT c.id, c.name, c.created_at,
                      (SELECT COUNT(*) FROM documents d WHERE d.collection_id = c.id) AS documents,
                      (SELECT COUNT(*) FROM chunks k WHERE k.collection_id = c.id) AS chunks
               FROM collections c ORDER BY c.created_at DESC"""
        ).fetchall()
        return [dict(r) for r in rows]


def get_collection(collection_id: int) -> dict | None:
    with session() as conn:
        row = conn.execute("SELECT * FROM collections WHERE id = ?", (collection_id,)).fetchone()
        return dict(row) if row else None


def delete_collection(collection_id: int) -> None:
    with session() as conn:
        conn.execute("DELETE FROM collections WHERE id = ?", (collection_id,))


def list_documents(collection_id: int) -> list[dict]:
    with session() as conn:
        rows = conn.execute(
            """SELECT d.id, d.url, d.title, COUNT(k.id) AS chunks
               FROM documents d LEFT JOIN chunks k ON k.document_id = d.id
               WHERE d.collection_id = ? GROUP BY d.id ORDER BY d.id""",
            (collection_id,),
        ).fetchall()
        return [dict(r) for r in rows]


# ---------- documents & chunks ----------

def add_document(collection_id: int, url: str, title: str, chunks: list[tuple[str, str]], embeddings: np.ndarray) -> int:
    """Insert (or replace) a document and its chunks. `chunks` is a list of (heading, text)."""
    with session() as conn:
        conn.execute("DELETE FROM documents WHERE collection_id = ? AND url = ?", (collection_id, url))
        cur = conn.execute(
            "INSERT INTO documents (collection_id, url, title) VALUES (?, ?, ?)", (collection_id, url, title)
        )
        doc_id = cur.lastrowid
        conn.executemany(
            "INSERT INTO chunks (document_id, collection_id, heading, text, embedding) VALUES (?, ?, ?, ?, ?)",
            [
                (doc_id, collection_id, heading, text, emb.astype(np.float32).tobytes())
                for (heading, text), emb in zip(chunks, embeddings)
            ],
        )
        return doc_id


def load_chunks(collection_id: int) -> list[dict]:
    with session() as conn:
        rows = conn.execute(
            """SELECT k.id, k.heading, k.text, k.embedding, d.url, d.title
               FROM chunks k JOIN documents d ON d.id = k.document_id
               WHERE k.collection_id = ? ORDER BY k.id""",
            (collection_id,),
        ).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        item["embedding"] = np.frombuffer(item["embedding"], dtype=np.float32)
        out.append(item)
    return out


# ---------- jobs ----------

def create_job(collection_id: int, source: str) -> int:
    with session() as conn:
        cur = conn.execute(
            "INSERT INTO jobs (collection_id, source, status, created_at) VALUES (?, ?, 'queued', ?)",
            (collection_id, source, time.time()),
        )
        return cur.lastrowid


def update_job(job_id: int, **fields) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k} = ?" for k in fields)
    with session() as conn:
        conn.execute(f"UPDATE jobs SET {cols} WHERE id = ?", (*fields.values(), job_id))


def list_jobs(collection_id: int) -> list[dict]:
    with session() as conn:
        rows = conn.execute(
            "SELECT * FROM jobs WHERE collection_id = ? ORDER BY id DESC", (collection_id,)
        ).fetchall()
        return [dict(r) for r in rows]


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)
