from __future__ import annotations

import logging
import secrets
import sys
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field

from server import config, service
from src.embed import EmbeddingError, redact
from server.keystore import (
    KeyRecord,
    KeyStore,
    QuotaExceeded,
    RateLimitExceeded,
    RegistrationLimitExceeded,
    RegistrationStore,
    UsageStore,
    generate_key,
    hash_key,
    mask_key_prefix,
    read_keys_file,
    write_keys_file,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("erjie.server")

key_store = KeyStore()
usage_store = UsageStore()
registration_store = RegistrationStore()
_REGISTER_LOCK = threading.Lock()


@asynccontextmanager
async def lifespan(app: FastAPI):
    service.startup_check()
    logger.info("服务就绪；已加载 %d 个 Key", key_store.count())
    yield


app = FastAPI(title="二阶变量知识库 API", version="0.1.0", lifespan=lifespan)


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=config.MAX_QUERY_CHARS)
    limit: int = Field(default=config.DEFAULT_SEARCH_LIMIT, ge=1)


def require_key(authorization: str | None = Header(default=None)) -> KeyRecord:
    if not authorization:
        raise HTTPException(
            status_code=401,
            detail="缺少 Authorization 头，需要 Bearer Key",
            headers={"WWW-Authenticate": "Bearer"},
        )
    scheme, _, token = authorization.partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(
            status_code=401,
            detail="Authorization 头格式应为 Bearer <key>",
            headers={"WWW-Authenticate": "Bearer"},
        )
    record = key_store.authenticate(token)
    if record is None:
        raise HTTPException(
            status_code=401,
            detail="无效的 API Key",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return record


def _consume(record: KeyRecord, cost: int) -> int:
    try:
        return usage_store.consume(record, cost=cost)
    except RateLimitExceeded as exc:
        raise HTTPException(
            status_code=429,
            detail=f"请求过于频繁，请 {exc.retry_after} 秒后重试",
            headers={"Retry-After": str(exc.retry_after)},
        )
    except QuotaExceeded:
        raise HTTPException(status_code=429, detail="今日调用额度已用完")


def consume_quota(record: KeyRecord = Depends(require_key)) -> KeyRecord:
    _consume(record, 1)
    return record


@app.get(config.API_PREFIX + "/health")
def health() -> dict:
    return service.health_info()


def client_ip(request: Request) -> str:
    """客户端 IP：由 uvicorn 的 proxy_headers 从受信任上游的 X-Forwarded-For 解析后写入 request.client。

    这里不直接读请求头，避免绕过 uvicorn 的信任范围伪造来源 IP。
    """
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _unique_reader_name(existing: set[str]) -> str:
    for _ in range(100):
        name = "reader-" + secrets.token_hex(3)
        if name not in existing:
            return name
    raise RuntimeError("无法生成唯一的读者 Key 名称")


def _register_reader(ip: str) -> dict:
    with _REGISTER_LOCK:
        now = time.time()
        registration_store.reserve(
            ip,
            now,
            per_minute=config.REGISTER_PER_IP_MINUTE,
            per_day=config.REGISTER_PER_IP_DAY,
        )
        items = read_keys_file(config.KEYS_PATH)
        existing = {str(item.get("name")) for item in items}
        name = _unique_reader_name(existing)
        key = generate_key()
        record = {
            "name": name,
            "key_hash": hash_key(key),
            "key_prefix": mask_key_prefix(key),
            "daily_limit": config.REGISTER_DAILY_LIMIT,
            "rate_limit_per_minute": config.REGISTER_RATE_LIMIT_PER_MINUTE,
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        items.append(record)
        write_keys_file(config.KEYS_PATH, items)
        registration_store.record_registration(ip, name, now)
        return {
            "key": key,
            "name": name,
            "daily_limit": record["daily_limit"],
            "rate_limit_per_minute": record["rate_limit_per_minute"],
        }


@app.post(config.API_PREFIX + "/register")
def register(request: Request) -> dict:
    """读者自助申请 Key（无需鉴权），明文 Key 只在本次响应体返回，不写日志。"""
    ip = client_ip(request)
    try:
        result = _register_reader(ip)
    except RegistrationLimitExceeded as exc:
        logger.warning("自助注册被限流: ip=%s reason=%s", ip, exc.reason)
        raise HTTPException(
            status_code=429,
            detail=exc.reason,
            headers={"Retry-After": str(exc.retry_after)},
        )
    logger.info("自助注册成功: name=%s ip=%s", result["name"], ip)
    return result


@app.post(config.API_PREFIX + "/search")
def search(payload: SearchRequest, record: KeyRecord = Depends(consume_quota)) -> dict:
    query = payload.query.strip()
    if not query:
        raise HTTPException(status_code=400, detail="query 不能为空")
    try:
        return service.search(query, payload.limit)
    except EmbeddingError as exc:
        detail = redact(f"检索后端 embedding 调用失败：{exc}")
        logger.error("%s", detail)
        raise HTTPException(status_code=502, detail=detail)
    except Exception as exc:
        logger.error("检索过程发生未预期错误: %s: %s", type(exc).__name__, redact(str(exc)))
        raise HTTPException(status_code=500, detail="检索服务内部错误")


@app.get(config.API_PREFIX + "/article/{aid}")
def article(aid: str, record: KeyRecord = Depends(consume_quota)) -> dict:
    item = service.get_article(aid)
    if item is None:
        raise HTTPException(status_code=404, detail="文章不存在")
    return item


@app.get(config.API_PREFIX + "/read/{aid}")
def read(
    aid: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=config.DEFAULT_READ_LIMIT, ge=1),
    record: KeyRecord = Depends(consume_quota),
) -> dict:
    limit = min(limit, config.MAX_READ_LIMIT)
    try:
        return service.read_article(aid, offset, limit)
    except service.ArticleNotFound:
        raise HTTPException(status_code=404, detail="文章不存在")
    except service.ArticleDeleted:
        raise HTTPException(status_code=410, detail="文章已删除，无法读取正文")


@app.get(config.API_PREFIX + "/quota")
def quota(record: KeyRecord = Depends(require_key)) -> dict:
    used = _consume(record, 0)
    return {
        "name": record.name,
        "daily_limit": record.daily_limit,
        "used": used,
        "remaining": max(0, record.daily_limit - used),
        "rate_limit_per_minute": record.rate_limit_per_minute,
        "date": usage_store.today(),
    }


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    uvicorn.run(
        app,
        host=config.HOST,
        port=config.PORT,
        log_level="info",
        proxy_headers=True,
        forwarded_allow_ips=config.FORWARDED_ALLOW_IPS,
    )


if __name__ == "__main__":
    main()
