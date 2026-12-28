from __future__ import annotations

import json
import sqlite3

import jieba
import numpy as np

from src.embed import encode, get_model_name
from src.paths import CHUNKS_DIR, INDEX_DB, INDEX_DIR, VECTORS_PATH


def tokenize(text: str) -> str:
    return " ".join(token.strip() for token in jieba.cut_for_search(text) if token.strip())


def build_index() -> dict:
    INDEX_DIR.mkdir(exist_ok=True)
    chunks = json.loads((CHUNKS_DIR / "chunks.json").read_text(encoding="utf-8"))
    if INDEX_DB.exists():
        INDEX_DB.unlink()

    conn = sqlite3.connect(INDEX_DB)
    conn.execute(
        """
        CREATE TABLE chunks (
            chunk_id TEXT PRIMARY KEY,
            aid TEXT NOT NULL,
            title TEXT NOT NULL,
            digest TEXT NOT NULL,
            link TEXT NOT NULL,
            published_at TEXT,
            text TEXT NOT NULL,
            tokens TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE VIRTUAL TABLE chunks_fts USING fts5(chunk_id, title, tokens, tokenize='unicode61')"
    )

    texts = [f"{chunk['title']}\n{chunk['text']}" for chunk in chunks]
    vectors = encode(texts)
    if vectors.shape[0] != len(chunks):
        raise RuntimeError(f"embedding 返回条数 {vectors.shape[0]} 与切块数 {len(chunks)} 不一致")
    np.save(VECTORS_PATH, vectors)

    for chunk in chunks:
        tokens = tokenize(f"{chunk['title']} {chunk['digest']} {chunk['text']}")
        conn.execute(
            """
            INSERT INTO chunks (
                chunk_id, aid, title, digest, link, published_at, text, tokens
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                chunk["chunk_id"],
                chunk["aid"],
                chunk["title"],
                chunk["digest"],
                chunk["link"],
                chunk["published_at"],
                chunk["text"],
                tokens,
            ),
        )
        conn.execute(
            "INSERT INTO chunks_fts (chunk_id, title, tokens) VALUES (?, ?, ?)",
            (chunk["chunk_id"], tokenize(chunk["title"]), tokens),
        )
    conn.commit()
    conn.close()
    meta = {
        "model": get_model_name(),
        "chunk_count": len(chunks),
        "vector_dim": int(vectors.shape[1]),
    }
    (INDEX_DIR / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return meta
