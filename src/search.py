from __future__ import annotations

import argparse
import json
import sqlite3
import sys

import numpy as np

from src.embed import EmbeddingError, encode
from src.index import tokenize
from src.paths import INDEX_DB, VECTORS_PATH

RRF_K = 60


def load_chunks(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    conn.row_factory = sqlite3.Row
    return list(conn.execute("SELECT * FROM chunks ORDER BY chunk_id"))


def keyword_ranks(conn: sqlite3.Connection, query: str, limit: int = 30) -> list[str]:
    tokens = tokenize(query)
    safe = [token.replace('"', "") for token in tokens.split() if token.replace('"', "")]
    if not safe:
        return []
    match = " OR ".join(f'"{token}"' for token in safe)
    rows = conn.execute(
        """
        SELECT chunk_id
        FROM chunks_fts
        WHERE chunks_fts MATCH ?
        ORDER BY rank
        LIMIT ?
        """,
        (match, limit),
    ).fetchall()
    return [row[0] for row in rows]


def vector_ranks(query: str, limit: int = 30) -> list[str]:
    conn = sqlite3.connect(INDEX_DB)
    chunk_ids = [row[0] for row in conn.execute("SELECT chunk_id FROM chunks ORDER BY chunk_id")]
    conn.close()
    vectors = np.load(VECTORS_PATH)
    query_vec = encode([query])[0]
    if vectors.ndim != 2 or vectors.shape[1] != query_vec.shape[0] or vectors.shape[0] != len(chunk_ids):
        raise RuntimeError(
            f"向量索引与当前 embedding 不匹配: vectors={vectors.shape}, "
            f"embedding_dim={query_vec.shape[0]}, chunks={len(chunk_ids)}。"
            "请重建索引: python -m src.build"
        )
    scores = vectors @ query_vec
    order = np.argsort(-scores)[:limit]
    return [chunk_ids[i] for i in order]


def fuse(keyword_ids: list[str], vector_ids: list[str]) -> list[tuple[str, float]]:
    scores: dict[str, float] = {}
    for rank, chunk_id in enumerate(keyword_ids, start=1):
        scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (RRF_K + rank)
    for rank, chunk_id in enumerate(vector_ids, start=1):
        scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (RRF_K + rank)
    return sorted(scores.items(), key=lambda item: item[1], reverse=True)


def snippet(text: str, query: str, width: int = 120) -> str:
    compact = " ".join(text.split())
    needles = [query.strip()]
    needles.extend(tokenize(query).split())
    seen: set[str] = set()
    for token in needles:
        token = token.strip().strip('"')
        if not token or token in seen or len(token) < 2:
            continue
        seen.add(token)
        pos = compact.find(token)
        if pos >= 0:
            start = max(0, pos - 20)
            return compact[start : start + width]
    return compact[:width]


def search(query: str, limit: int = 5) -> list[dict]:
    if not INDEX_DB.exists() or not VECTORS_PATH.exists():
        raise SystemExit("Index missing. Run: python -m src.build")
    conn = sqlite3.connect(INDEX_DB)
    conn.row_factory = sqlite3.Row
    fused = fuse(keyword_ranks(conn, query), vector_ranks(query))
    rows = {
        row["chunk_id"]: row
        for row in conn.execute("SELECT * FROM chunks")
    }
    conn.close()

    results = []
    seen = set()
    for chunk_id, score in fused:
        row = rows[chunk_id]
        if row["aid"] in seen:
            continue
        seen.add(row["aid"])
        results.append(
            {
                "title": row["title"],
                "published_at": row["published_at"],
                "digest": row["digest"],
                "snippet": snippet(row["text"], query),
                "link": row["link"],
                "score": round(float(score), 6),
            }
        )
        if len(results) >= limit:
            break
    return results


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="检索二阶变量公众号文章")
    parser.add_argument("query")
    parser.add_argument("--limit", type=int, default=5)
    args = parser.parse_args()
    try:
        results = search(args.query, args.limit)
    except EmbeddingError as exc:
        raise SystemExit(f"embedding 调用失败：{exc}")
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
