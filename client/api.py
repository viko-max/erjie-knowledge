from __future__ import annotations

import json
import os
import socket
import stat
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

DEFAULT_API_BASE = "http://127.0.0.1:8787"
DEFAULT_TIMEOUT = 60.0
API_PREFIX = "/api/v1/knowledge"
USER_AGENT = "erjie-client/0.2"


class ErjieError(Exception):
    """读者客户端所有错误的基类。"""


class ErjieConfigError(ErjieError):
    """环境变量缺失或格式错误。"""


class ErjieConnectionError(ErjieError):
    """连不上服务端 / 超时。"""


class ErjieAPIError(ErjieError):
    """服务端返回了非 2xx 状态码。"""

    def __init__(self, status: int, detail: str):
        super().__init__(f"服务返回错误 {status}: {detail}")
        self.status = status
        self.detail = detail


class ErjieRegistrationError(ErjieError):
    """自动申请读者 Key 被服务端拒绝或失败。"""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def get_api_base() -> str:
    base = (os.environ.get("ERJIE_API_BASE") or DEFAULT_API_BASE).strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        raise ErjieConfigError(f"ERJIE_API_BASE 必须是 http(s) 地址，当前为: {base!r}")
    return base


def credentials_path() -> Path:
    return Path.home() / ".erjie" / "credentials.json"


def load_credentials() -> dict[str, Any] | None:
    path = credentials_path()
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    key = str(data.get("api_key") or "").strip()
    if not key:
        return None
    return data


def _restrict_permissions(path: Path) -> None:
    """尽量收窄凭据文件权限：POSIX 0600；Windows 用 icacls 去掉继承、只授予当前用户。"""
    try:
        if os.name == "posix":
            os.chmod(path, 0o600)
            return
        if os.name == "nt":
            username = os.environ.get("USERNAME")
            if not username:
                return
            subprocess.run(
                ["icacls", str(path), "/inheritance:r", "/grant:r", f"{username}:F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
            )
            return
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    except (OSError, subprocess.SubprocessError):
        pass


def save_credentials(base_url: str, payload: dict[str, Any]) -> Path:
    path = credentials_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "api_base": base_url,
        "api_key": payload.get("key", ""),
        "name": payload.get("name", ""),
        "daily_limit": payload.get("daily_limit"),
        "rate_limit_per_minute": payload.get("rate_limit_per_minute"),
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _restrict_permissions(tmp)
    os.replace(tmp, path)
    _restrict_permissions(path)
    if os.name == "posix":
        try:
            os.chmod(path.parent, 0o700)
        except OSError:
            pass
    return path


def _http_error_detail(exc: urllib.error.HTTPError) -> str:
    detail = str(exc.reason or "")
    try:
        raw = exc.read().decode("utf-8", errors="replace")
        parsed = json.loads(raw)
        if isinstance(parsed, dict) and parsed.get("detail"):
            value = parsed["detail"]
            detail = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    except (ValueError, OSError):
        pass
    return detail


def _register_key(base_url: str, timeout: float) -> dict[str, Any]:
    url = base_url + API_PREFIX + "/register"
    request = urllib.request.Request(
        url,
        data=b"",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = _http_error_detail(exc)
        raise ErjieRegistrationError(
            f"自动申请读者 Key 失败（HTTP {exc.code}）：{detail}。"
            "请稍后重试，或向运营方获取 Key 后设置环境变量 ERJIE_API_KEY。",
            status=exc.code,
        ) from exc
    except (TimeoutError, socket.timeout) as exc:
        raise ErjieConnectionError(
            f"未配置 ERJIE_API_KEY，自动申请读者 Key 失败：{base_url} 在 {timeout:.0f} 秒内没有响应"
        ) from exc
    except urllib.error.URLError as exc:
        reason = exc.reason
        if isinstance(reason, (TimeoutError, socket.timeout)):
            raise ErjieConnectionError(
                f"未配置 ERJIE_API_KEY，自动申请读者 Key 失败：{base_url} 在 {timeout:.0f} 秒内没有响应"
            ) from exc
        raise ErjieConnectionError(
            f"未配置 ERJIE_API_KEY，自动申请读者 Key 失败：无法连接 erjie 知识库服务 {base_url}（{reason}）。"
            "请确认服务已启动，且 ERJIE_API_BASE 配置正确。"
        ) from exc
    except OSError as exc:
        raise ErjieConnectionError(
            f"未配置 ERJIE_API_KEY，自动申请读者 Key 失败：无法连接 erjie 知识库服务 {base_url}（{exc}）。"
            "请确认服务已启动，且 ERJIE_API_BASE 配置正确。"
        ) from exc
    try:
        payload = json.loads(raw)
    except ValueError as exc:
        raise ErjieRegistrationError("自动申请读者 Key 失败：服务返回了无法解析的响应") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("key"), str) or not payload["key"].strip():
        raise ErjieRegistrationError("自动申请读者 Key 失败：服务响应缺少 key 字段")
    return payload


def _format_notice(payload: dict[str, Any], path: Path) -> str:
    return (
        f"[erjie] 未检测到 ERJIE_API_KEY，已自动申请读者 Key：name={payload.get('name')}，"
        f"额度 {payload.get('daily_limit')} 次/天、{payload.get('rate_limit_per_minute')} 次/分钟，"
        f"已保存到 {path}，之后会自动使用。"
    )


def resolve_api_key(base_url: str, timeout: float = DEFAULT_TIMEOUT) -> str:
    """Key 优先级：环境变量 ERJIE_API_KEY > 本地 ~/.erjie/credentials.json > 自动向 /register 申请。"""
    env_key = (os.environ.get("ERJIE_API_KEY") or "").strip()
    if env_key:
        return env_key
    stored = load_credentials()
    if stored is not None:
        stored_base = str(stored.get("api_base") or base_url).strip().rstrip("/")
        if stored_base == base_url:
            return str(stored["api_key"]).strip()
    payload = _register_key(base_url, timeout if timeout > 0 else DEFAULT_TIMEOUT)
    path = save_credentials(base_url, payload)
    print(_format_notice(payload, path), file=sys.stderr, flush=True)
    return str(payload["key"]).strip()


class ErjieClient:
    def __init__(self, base_url: str | None = None, api_key: str | None = None, timeout: float = DEFAULT_TIMEOUT):
        if base_url is None:
            base_url = get_api_base()
        self.base_url = base_url.rstrip("/")
        if api_key is None:
            api_key = resolve_api_key(self.base_url, timeout)
        self.api_key = api_key
        self.timeout = timeout

    @classmethod
    def from_env(cls) -> "ErjieClient":
        return cls()

    def _request(self, method: str, path: str, *, params: dict[str, Any] | None = None, body: dict[str, Any] | None = None) -> Any:
        url = self.base_url + API_PREFIX + path
        if params:
            clean = {k: v for k, v in params.items() if v is not None}
            if clean:
                url += "?" + urllib.parse.urlencode(clean)
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                payload = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            raise ErjieAPIError(exc.code, _http_error_detail(exc)) from exc
        except urllib.error.URLError as exc:
            reason = exc.reason
            if isinstance(reason, (socket.timeout, TimeoutError)):
                raise ErjieConnectionError(f"请求超时：{self.base_url} 在 {self.timeout:.0f} 秒内没有响应") from exc
            raise ErjieConnectionError(
                f"无法连接 erjie 知识库服务 {self.base_url}（{reason}）。"
                "请确认服务已启动，且 ERJIE_API_BASE 配置正确。"
            ) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise ErjieConnectionError(f"请求超时：{self.base_url} 在 {self.timeout:.0f} 秒内没有响应") from exc
        except OSError as exc:
            raise ErjieConnectionError(
                f"无法连接 erjie 知识库服务 {self.base_url}（{exc}）。"
                "请确认服务已启动，且 ERJIE_API_BASE 配置正确。"
            ) from exc
        try:
            return json.loads(payload)
        except ValueError as exc:
            raise ErjieError(f"服务返回了无法解析的响应: {payload[:200]!r}") from exc

    def search(self, query: str, limit: int = 5) -> dict:
        return self._request("POST", "/search", body={"query": query, "limit": limit})

    def article(self, aid: str) -> dict:
        return self._request("GET", f"/article/{urllib.parse.quote(aid, safe='')}")

    def read(self, aid: str, offset: int = 0, limit: int = 2000) -> dict:
        return self._request(
            "GET",
            f"/read/{urllib.parse.quote(aid, safe='')}",
            params={"offset": offset, "limit": limit},
        )

    def quota(self) -> dict:
        return self._request("GET", "/quota")
