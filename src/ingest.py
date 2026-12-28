from __future__ import annotations

import json
from pathlib import Path

from src.paths import ARTICLES_DIR, CATALOG_PATH

CATALOG_FIELDS = (
    "aid",
    "appmsgid",
    "title",
    "digest",
    "link",
    "cover",
    "published_at",
    "update_time",
    "is_deleted",
    "publish_type",
)


def _load_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def records_from_payload(payload: object) -> list[dict]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        if "aid" in payload and "title" in payload:
            return [payload]
        for key in ("articles", "items", "records"):
            if isinstance(payload.get(key), list):
                return payload[key]
    raise ValueError("Ingest file must be an article object, a list, or {articles: [...]}")


def _same_record(old: dict, new: dict) -> bool:
    keys = ("title", "digest", "link", "published_at", "is_deleted", "body")
    return all(old.get(key) == new.get(key) for key in keys)


def write_article(record: dict) -> str:
    aid = record.get("aid")
    if not aid or not record.get("title") or not record.get("link"):
        raise ValueError("Article needs aid, title, link")
    ARTICLES_DIR.mkdir(exist_ok=True)
    path = ARTICLES_DIR / f"{aid}.json"
    if path.exists():
        old = _load_json(path)
        if _same_record(old, record):
            return "skipped"
        path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return "updated"
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return "added"


def refresh_catalog() -> dict:
    articles = []
    deleted = 0
    for path in sorted(ARTICLES_DIR.glob("*.json")):
        record = _load_json(path)
        if record.get("is_deleted"):
            deleted += 1
        articles.append({key: record.get(key) for key in CATALOG_FIELDS})
    articles.sort(key=lambda item: item.get("published_at") or "", reverse=True)
    catalog = {
        "account": "二阶变量",
        "source": "mp.weixin.qq.com publish records",
        "publish_record_count": len({item.get("appmsgid") for item in articles}),
        "article_count": len(articles),
        "deleted_count": deleted,
        "articles": articles,
    }
    CATALOG_PATH.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return catalog


def ingest_payload(payload: object) -> dict:
    counts = {"added": 0, "updated": 0, "skipped": 0}
    aids: list[str] = []
    for record in records_from_payload(payload):
        action = write_article(record)
        counts[action] += 1
        aids.append(str(record["aid"]))
    catalog = refresh_catalog()
    return {**counts, "aids": aids, "article_count": catalog["article_count"]}
