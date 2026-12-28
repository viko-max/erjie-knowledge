from __future__ import annotations

import json
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np

from src.paths import MODEL_NAME, ROOT

DEFAULT_MODEL = MODEL_NAME
DEFAULT_BASE_URL = "https://qianfan.baidubce.com/v2/embeddings"
MAX_BATCH_SIZE = 16
DEFAULT_TIMEOUT = 30.0
MAX_RETRIES = 3
RETRY_BACKOFF_BASE = 1.0
RETRY_BACKOFF_MAX = 8.0
RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}
ENV_PATH = ROOT / ".env"

_SECRET_PATTERNS = (
    re.compile(r"bce-v3/[A-Za-z0-9._~+/=\-]+"),
    re.compile(r"(?i)bearer\s+[^\s\"',}]+"),
)


class EmbeddingError(RuntimeError):
    """embedding 后端调用失败（消息已脱敏，不含 API Key）。"""


class EmbeddingConfigError(EmbeddingError):
    """缺少 QIANFAN_API_KEY 或配置非法。"""


class EmbeddingAuthError(EmbeddingError):
    """千帆 embedding 鉴权失败（Key 错误或失效）。"""


class _RetryableError(Exception):
    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


def redact(text: str, api_key: str | None = None) -> str:
    """把文本中可能出现的 API Key / Bearer token 替换为 ***。"""
    out = str(text)
    if api_key:
        out = out.replace(api_key, "***")
    for pattern in _SECRET_PATTERNS:
        out = pattern.sub("***", out)
    return out


def get_model_name() -> str:
    return (os.environ.get("ERJIE_EMBED_MODEL") or DEFAULT_MODEL).strip()


def get_base_url() -> str:
    return (os.environ.get("ERJIE_EMBED_BASE_URL") or DEFAULT_BASE_URL).strip()


def _get_timeout() -> float:
    raw = (os.environ.get("ERJIE_EMBED_TIMEOUT") or "").strip()
    if not raw:
        return DEFAULT_TIMEOUT
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_TIMEOUT
    return value if value > 0 else DEFAULT_TIMEOUT


def _read_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    try:
        content = path.read_text(encoding="utf-8-sig")
    except OSError:
        return values
    for raw in content.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        if "=" not in line:
            continue
        name, _, value = line.partition("=")
        name = name.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if name:
            values[name] = value.strip()
    return values


def _resolve_api_key(required: bool = True) -> str:
    key = (os.environ.get("QIANFAN_API_KEY") or "").strip()
    if not key:
        key = (_read_dotenv(ENV_PATH).get("QIANFAN_API_KEY") or "").strip()
    if not key and required:
        raise EmbeddingConfigError(
            "缺少 QIANFAN_API_KEY：请在项目根 .env 中写入 QIANFAN_API_KEY=...，或设置同名环境变量"
        )
    return key


def get_api_key() -> str:
    return _resolve_api_key(required=True)


def describe_config() -> dict:
    """返回不含 Key 的 embedding 配置描述（用于健康检查与日志）。"""
    return {
        "backend": "qianfan",
        "model": get_model_name(),
        "base_url": get_base_url(),
        "key_configured": bool(_resolve_api_key(required=False)),
    }


def _extract_detail(body: str, api_key: str) -> str:
    text = ""
    if body:
        try:
            parsed = json.loads(body)
        except ValueError:
            text = body.strip()
        else:
            if isinstance(parsed, dict):
                err = parsed.get("error")
                if isinstance(err, dict):
                    text = str(err.get("message") or err.get("code") or err.get("type") or "")
                elif err:
                    text = str(err)
                if not text:
                    parts = [
                        str(parsed[key])
                        for key in ("code", "message", "error_msg", "detail")
                        if parsed.get(key)
                    ]
                    text = " ".join(parts)
            elif parsed is not None:
                text = str(parsed)
    text = redact(" ".join(text.split()), api_key)
    return text[:300]


def _parse_retry_after(headers) -> float | None:
    if headers is None:
        return None
    value = headers.get("Retry-After")
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return None


def _post_json(batch: list[str], *, api_key: str, model: str, base_url: str, timeout: float) -> str:
    payload = {"model": model, "input": batch}
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "erjie-knowledge/0.2",
    }
    request = urllib.request.Request(base_url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        status = int(exc.code)
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="replace")
        except OSError:
            pass
        detail = _extract_detail(body, api_key)
        if status in (401, 403):
            hint = detail or "请检查 QIANFAN_API_KEY 是否正确且有效"
            raise EmbeddingAuthError(
                redact(f"千帆 embedding 鉴权失败 (HTTP {status})：{hint}", api_key)
            ) from None
        if status == 404:
            hint = detail or "接口或模型不存在"
            raise EmbeddingError(
                redact(
                    f"千帆 embedding 请求失败 (HTTP 404)：{hint}；请检查 ERJIE_EMBED_MODEL"
                    f"（当前 {model}）与 ERJIE_EMBED_BASE_URL（当前 {base_url}）",
                    api_key,
                )
            ) from None
        if status in RETRYABLE_STATUS:
            raise _RetryableError(
                redact(f"HTTP {status}: {detail or '无响应详情'}", api_key),
                retry_after=_parse_retry_after(exc.headers),
            ) from None
        raise EmbeddingError(
            redact(f"千帆 embedding 请求失败 (HTTP {status})：{detail or '无响应详情'}", api_key)
        ) from None
    except (TimeoutError, socket.timeout):
        raise _RetryableError(f"请求超时（{timeout:.0f}s）") from None
    except urllib.error.URLError as exc:
        reason = exc.reason
        if isinstance(reason, (TimeoutError, socket.timeout)):
            raise _RetryableError(f"请求超时（{timeout:.0f}s）") from None
        raise _RetryableError(redact(f"网络错误：{reason}", api_key)) from None
    except OSError as exc:
        raise _RetryableError(redact(f"网络错误：{exc}", api_key)) from None


def _parse_response(raw: str, expected: int, api_key: str) -> list[list[float]]:
    try:
        payload = json.loads(raw)
    except ValueError:
        raise EmbeddingError(redact(f"千帆 embedding 返回了非 JSON 响应：{raw[:200]}", api_key)) from None
    if not isinstance(payload, dict):
        raise EmbeddingError("千帆 embedding 返回格式异常：顶层不是 JSON 对象")
    if payload.get("error"):
        detail = _extract_detail(raw, api_key) or "未知错误"
        raise EmbeddingError(redact(f"千帆 embedding 返回错误：{detail}", api_key))
    data = payload.get("data")
    if not isinstance(data, list) or len(data) != expected:
        got = len(data) if isinstance(data, list) else "无 data 字段"
        raise EmbeddingError(f"千帆 embedding 返回格式异常：期望 {expected} 条向量，实际 {got}")
    ordered: list[tuple[int, list[float]]] = []
    for pos, item in enumerate(data):
        if not isinstance(item, dict):
            raise EmbeddingError("千帆 embedding 返回格式异常：data 项不是对象")
        index = item.get("index", pos)
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < expected:
            raise EmbeddingError(f"千帆 embedding 返回格式异常：index 非法 ({index!r})")
        embedding = item.get("embedding")
        if not isinstance(embedding, list) or not embedding:
            raise EmbeddingError("千帆 embedding 返回格式异常：embedding 缺失或为空")
        ordered.append((index, embedding))
    if len({index for index, _ in ordered}) != expected:
        raise EmbeddingError("千帆 embedding 返回格式异常：index 重复或缺失")
    ordered.sort(key=lambda pair: pair[0])
    return [embedding for _, embedding in ordered]


def _request_with_retries(
    batch: list[str], *, api_key: str, model: str, base_url: str, timeout: float
) -> list[list[float]]:
    last_message = ""
    for attempt in range(MAX_RETRIES + 1):
        try:
            raw = _post_json(batch, api_key=api_key, model=model, base_url=base_url, timeout=timeout)
            return _parse_response(raw, len(batch), api_key)
        except _RetryableError as exc:
            last_message = str(exc)
            if attempt >= MAX_RETRIES:
                break
            delay = min(RETRY_BACKOFF_MAX, RETRY_BACKOFF_BASE * (2**attempt))
            if exc.retry_after is not None:
                delay = max(delay, min(exc.retry_after, 30.0))
            print(
                f"[embed] 将在 {delay:.1f}s 后进行第 {attempt + 1}/{MAX_RETRIES} 次重试："
                f"{redact(last_message, api_key)[:160]}",
                file=sys.stderr,
                flush=True,
            )
            time.sleep(delay)
    raise EmbeddingError(
        redact(f"千帆 embedding 调用失败（已重试 {MAX_RETRIES} 次）：{last_message}", api_key)
    )


def encode(texts: list[str]) -> np.ndarray:
    """把文本编码为 L2 归一化的 float32 向量，形状 (len(texts), dim)。

    后端：百度千帆 POST /v2/embeddings，默认模型 qwen3-embedding-8b（4096 维）。
    每批最多 16 条，失败按指数退避重试 3 次；任何失败都抛 EmbeddingError 子类，不返回空数组。
    """
    if not isinstance(texts, (list, tuple)) or not texts:
        raise ValueError("encode(texts) 需要非空文本列表")
    clean_texts = [str(text) for text in texts]
    if any(not text.strip() for text in clean_texts):
        raise ValueError("encode(texts) 不接受空文本")
    api_key = get_api_key()
    model = get_model_name()
    base_url = get_base_url()
    timeout = _get_timeout()

    rows: list[list[float]] = []
    dim: int | None = None
    total = len(clean_texts)
    batches = [clean_texts[start : start + MAX_BATCH_SIZE] for start in range(0, total, MAX_BATCH_SIZE)]
    for index, batch in enumerate(batches, start=1):
        vectors = _request_with_retries(batch, api_key=api_key, model=model, base_url=base_url, timeout=timeout)
        for vector in vectors:
            if dim is None:
                dim = len(vector)
            elif len(vector) != dim:
                raise EmbeddingError(f"千帆 embedding 返回维度不一致：{len(vector)} 与 {dim}")
        rows.extend(vectors)
        if len(batches) > 1:
            print(f"[embed] {min(index * MAX_BATCH_SIZE, total)}/{total} 条已编码", file=sys.stderr, flush=True)

    try:
        array = np.asarray(rows, dtype=np.float32)
    except (TypeError, ValueError) as exc:
        raise EmbeddingError(redact(f"千帆 embedding 返回的向量无法转换为数值数组：{exc}", api_key)) from None
    if array.ndim != 2 or array.shape[0] != total or array.shape[1] == 0:
        raise EmbeddingError(f"千帆 embedding 返回形状异常：{array.shape}")
    if not np.isfinite(array).all():
        raise EmbeddingError("千帆 embedding 返回了 NaN/Inf 数值")
    norms = np.linalg.norm(array, axis=1, keepdims=True)
    if bool((norms <= 0).any()):
        raise EmbeddingError("千帆 embedding 返回了零向量")
    return (array / norms).astype(np.float32)
