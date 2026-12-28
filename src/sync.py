from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from src.ingest import ingest_payload
from src.paths import ARTICLES_DIR, CHUNKS_DIR, CLEAN_DIR, INDEX_DB, VECTORS_PATH


def status() -> dict:
    articles = list(ARTICLES_DIR.glob("*.json"))
    deleted = 0
    live = 0
    newest = ""
    for path in articles:
        record = json.loads(path.read_text(encoding="utf-8"))
        if record.get("is_deleted"):
            deleted += 1
        else:
            live += 1
        published = record.get("published_at") or ""
        if published > newest:
            newest = published
    clean_index = CLEAN_DIR / "index.json"
    clean_count = 0
    if clean_index.exists():
        clean_count = len(json.loads(clean_index.read_text(encoding="utf-8")))
    chunk_count = 0
    chunks_path = CHUNKS_DIR / "chunks.json"
    if chunks_path.exists():
        chunk_count = len(json.loads(chunks_path.read_text(encoding="utf-8")))
    sqlite_count = 0
    if INDEX_DB.exists():
        conn = sqlite3.connect(INDEX_DB)
        sqlite_count = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        conn.close()
    healthy = (
        live == clean_count
        and chunk_count == sqlite_count
        and chunk_count > 0
        and VECTORS_PATH.exists()
        and deleted == len(articles) - live
    )
    return {
        "articles": len(articles),
        "live": live,
        "deleted": deleted,
        "clean": clean_count,
        "chunks": chunk_count,
        "sqlite": sqlite_count,
        "newest": newest,
        "healthy": healthy,
    }


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="同步二阶变量公众号语料")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--ingest", type=Path)
    parser.add_argument("--no-rebuild", action="store_true")
    args = parser.parse_args()

    if args.ingest:
        payload = json.loads(args.ingest.read_text(encoding="utf-8"))
        result = ingest_payload(payload)
        if not args.no_rebuild:
            from src.build import main as build_main

            build_main()
        result["status"] = status()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    report = status()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["healthy"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
