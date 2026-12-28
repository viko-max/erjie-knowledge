from __future__ import annotations

import json
import logging
import sqlite3
import threading

import numpy as np

from src.embed import describe_config, get_api_key, get_model_name
from src.paths import CATALOG_PATH, CLEAN_DIR, INDEX_DB, INDEX_DIR, VECTORS_PATH
from src.search import search as local_search
from server import config

logger = logging.getLogger("erjie.service")
_SEARCH_LOCK = threading.Lock()
_SETS_LOCK = threading.Lock()
_sets_cache: tuple[tuple[float, float], set[str], set[str]] | None = None
_ready = False


class ArticleNotFound(Exception):
    pass


class ArticleDeleted(Exception):
    pass


def _index_meta() -> dict:
    meta_path = INDEX_DIR / "meta.json"
    if not meta_path.exists():
        return {}
    return json.loads(meta_path.read_text(encoding="utf-8"))


def startup_check() -> dict:
    """启动时检查索引与 embedding 配置（不加载本地模型，也不调用千帆接口）。"""
    global _ready
    if not INDEX_DB.exists() or not VECTORS_PATH.exists():
        raise RuntimeError("检索索引不存在，请先在项目目录运行: python -m src.build")
    meta = _index_meta()
    vectors = np.load(VECTORS_PATH, mmap_mode="r")
    if vectors.ndim != 2 or vectors.shape[1] == 0:
        raise RuntimeError(f"向量文件形状异常: {vectors.shape}，请重建索引: python -m src.build")
    dim = int(vectors.shape[1])
    expected_dim = meta.get("vector_dim")
    if expected_dim is not None and int(expected_dim) != dim:
        raise RuntimeError(
            f"索引不一致: vectors.npy 维度 {dim} != index/meta.json vector_dim {expected_dim}，"
            "请重建索引: python -m src.build"
        )
    model = get_model_name()
    if meta.get("model") and str(meta.get("model")) != model:
        raise RuntimeError(
            f"索引模型 ({meta.get('model')}) 与当前 embedding 模型 ({model}) 不一致，"
            "请重建索引: python -m src.build"
        )
    get_api_key()  # 缺少 QIANFAN_API_KEY 时启动即报错
    info = describe_config()
    logger.info(
        "索引就绪: model=%s vector_dim=%d chunks=%s；embedding 后端=%s 端点=%s（每次查询调用一次接口）",
        model,
        dim,
        meta.get("chunk_count"),
        info["backend"],
        info["base_url"],
    )
    _ready = True
    return meta


def health_info() -> dict:
    conn = sqlite3.connect(INDEX_DB)
    try:
        chunks = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        articles = conn.execute("SELECT COUNT(DISTINCT aid) FROM chunks").fetchone()[0]
    finally:
        conn.close()
    meta = _index_meta()
    info = describe_config()
    return {
        "status": "ok",
        "service": "erjie-knowledge",
        "articles": articles,
        "chunks": chunks,
        "model": meta.get("model"),
        "vector_dim": meta.get("vector_dim"),
        "embedding_backend": info["backend"],
        "embedding_model": info["model"],
        "key_configured": info["key_configured"],
        "model_ready": _ready,
    }


def _load_catalog() -> dict[str, dict]:
    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    return {str(item["aid"]): item for item in catalog.get("articles", [])}


def _article_sets() -> tuple[set[str], set[str]]:
    """返回 (可检索文章 aid 集合, 已删除文章 aid 集合)，按文件 mtime 缓存。"""
    global _sets_cache
    clean_index = CLEAN_DIR / "index.json"
    key = (CATALOG_PATH.stat().st_mtime, clean_index.stat().st_mtime)
    with _SETS_LOCK:
        if _sets_cache is not None and _sets_cache[0] == key:
            return _sets_cache[1], _sets_cache[2]
    catalog = _load_catalog()
    deleted = {aid for aid, item in catalog.items() if item.get("is_deleted")}
    clean_items = json.loads(clean_index.read_text(encoding="utf-8"))
    active = {str(item["aid"]) for item in clean_items} - deleted
    with _SETS_LOCK:
        _sets_cache = (key, active, deleted)
    return active, deleted


def search(query: str, limit: int = config.DEFAULT_SEARCH_LIMIT) -> dict:
    limit = max(1, min(int(limit), config.MAX_SEARCH_LIMIT))
    with _SEARCH_LOCK:
        raw = local_search(query, config.MAX_SEARCH_LIMIT)

    active, deleted = _article_sets()
    conn = sqlite3.connect(INDEX_DB)
    try:
        link_to_aid = {link: aid for link, aid in conn.execute("SELECT link, aid FROM chunks")}
    finally:
        conn.close()

    results: list[dict] = []
    seen_aids: set[str] = set()
    for row in raw:
        link = row.get("link") or ""
        aid = link_to_aid.get(link)
        if not aid or aid in seen_aids:
            continue
        # 二次防线：只放行未删除且在清洗索引里的文章，且链接必须是微信原文链接
        if aid not in active or aid in deleted:
            continue
        if not link.startswith(("https://mp.weixin.qq.com/", "http://mp.weixin.qq.com/")):
            continue
        seen_aids.add(aid)
        results.append(
            {
                "aid": aid,
                "title": row.get("title", ""),
                "published_at": row.get("published_at"),
                "digest": row.get("digest", ""),
                "snippet": row.get("snippet", ""),
                "link": link,
                "score": row.get("score"),
            }
        )
        if len(results) >= limit:
            break
    return {"query": query, "limit": limit, "count": len(results), "results": results}


def get_article(aid: str) -> dict | None:
    item = _load_catalog().get(aid)
    if item is None:
        return None
    return {
        "aid": str(item["aid"]),
        "title": item.get("title", ""),
        "published_at": item.get("published_at"),
        "digest": item.get("digest", ""),
        "link": item.get("link", ""),
        "is_deleted": bool(item.get("is_deleted")),
    }


def read_article(aid: str, offset: int = 0, limit: int = config.DEFAULT_READ_LIMIT) -> dict:
    item = _load_catalog().get(aid)
    if item is None:
        raise ArticleNotFound(aid)
    if item.get("is_deleted"):
        raise ArticleDeleted(aid)
    clean_path = CLEAN_DIR / f"{aid}.json"
    if not clean_path.exists():
        raise ArticleNotFound(aid)
    record = json.loads(clean_path.read_text(encoding="utf-8"))
    body = record.get("body") or ""
    total = len(body)
    offset = max(0, int(offset))
    limit = max(1, int(limit))
    if offset >= total:
        content = ""
        next_offset = None
    else:
        content = body[offset : offset + limit]
        end = offset + len(content)
        next_offset = end if end < total else None
    return {
        "aid": aid,
        "title": record.get("title") or item.get("title", ""),
        "published_at": record.get("published_at") or item.get("published_at"),
        "link": record.get("link") or item.get("link", ""),
        "offset": offset,
        "limit": limit,
        "total_chars": total,
        "returned_chars": len(content),
        "next_offset": next_offset,
        "has_more": next_offset is not None,
        "content": content,
    }
