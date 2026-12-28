from __future__ import annotations

import json
import re

from src.paths import CHUNKS_DIR, CLEAN_DIR

TARGET_MIN = 400
TARGET_MAX = 700
SENTENCE_RE = re.compile(r".+?(?:[。！？!?；;]|$)", re.S)


def split_paragraphs(body: str) -> list[str]:
    parts = [part.strip() for part in body.split("\n") if part.strip()]
    return parts or ([body.strip()] if body.strip() else [])


def split_units(body: str) -> list[str]:
    units: list[str] = []
    for para in split_paragraphs(body):
        if len(para) <= TARGET_MAX:
            units.append(para)
            continue
        sentences = [item.strip() for item in SENTENCE_RE.findall(para) if item.strip()]
        if not sentences:
            for start in range(0, len(para), TARGET_MAX):
                units.append(para[start : start + TARGET_MAX])
            continue
        units.extend(sentences)
    return units


def chunk_article(article: dict) -> list[dict]:
    paragraphs = split_units(article["body"])
    chunks: list[dict] = []
    buf: list[str] = []
    size = 0

    def flush() -> None:
        nonlocal buf, size
        if not buf:
            return
        text = "\n".join(buf).strip()
        chunks.append(
            {
                "chunk_id": f"{article['aid']}_{len(chunks) + 1:03d}",
                "aid": article["aid"],
                "title": article["title"],
                "digest": article["digest"],
                "link": article["link"],
                "published_at": article["published_at"],
                "text": text,
            }
        )
        buf = []
        size = 0

    for para in paragraphs:
        if size and size + len(para) > TARGET_MAX and size >= TARGET_MIN:
            flush()
        buf.append(para)
        size += len(para)
        if size >= TARGET_MAX:
            flush()
    flush()
    if not chunks and article["body"].strip():
        chunks.append(
            {
                "chunk_id": f"{article['aid']}_001",
                "aid": article["aid"],
                "title": article["title"],
                "digest": article["digest"],
                "link": article["link"],
                "published_at": article["published_at"],
                "text": article["body"].strip(),
            }
        )
    return chunks


def chunk_all() -> list[dict]:
    CHUNKS_DIR.mkdir(exist_ok=True)
    articles = json.loads((CLEAN_DIR / "index.json").read_text(encoding="utf-8"))
    chunks: list[dict] = []
    for article in articles:
        chunks.extend(chunk_article(article))
    (CHUNKS_DIR / "chunks.json").write_text(
        json.dumps(chunks, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return chunks


if __name__ == "__main__":
    items = chunk_all()
    print(f"chunks {len(items)}")
