from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from server import config


def generate_key() -> str:
    return "erjie_" + secrets.token_urlsafe(24)


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def mask_key_prefix(key: str) -> str:
    return key[:12]


def _atomic_write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


@dataclass(frozen=True)
class KeyRecord:
    name: str
    key_hash: str
    key_prefix: str
    daily_limit: int = config.DEFAULT_DAILY_LIMIT
    rate_limit_per_minute: int = config.DEFAULT_RATE_LIMIT_PER_MINUTE
    created_at: str = ""


class RateLimitExceeded(Exception):
    def __init__(self, retry_after: int):
        super().__init__(f"rate limit exceeded, retry after {retry_after}s")
        self.retry_after = retry_after


class QuotaExceeded(Exception):
    pass


def read_keys_file(path: Path) -> list[dict]:
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    keys = data.get("keys") if isinstance(data, dict) else None
    return [item for item in keys if isinstance(item, dict)] if isinstance(keys, list) else []


def write_keys_file(path: Path, keys: list[dict]) -> None:
    _atomic_write(path, {"keys": keys})


def _records_from_dicts(items: list[dict]) -> dict[str, KeyRecord]:
    records: dict[str, KeyRecord] = {}
    for item in items:
        key_hash = item.get("key_hash")
        name = item.get("name")
        if not key_hash or not name:
            continue
        records[str(key_hash)] = KeyRecord(
            name=str(name),
            key_hash=str(key_hash),
            key_prefix=str(item.get("key_prefix") or ""),
            daily_limit=int(item.get("daily_limit", config.DEFAULT_DAILY_LIMIT)),
            rate_limit_per_minute=int(
                item.get("rate_limit_per_minute", config.DEFAULT_RATE_LIMIT_PER_MINUTE)
            ),
            created_at=str(item.get("created_at") or ""),
        )
    return records


class KeyStore:
    """读取 server/keys.json；文件变化时自动重载，加/撤 Key 无需重启服务。"""

    def __init__(self, path: Path | None = None):
        self.path = Path(path or config.KEYS_PATH)
        self._lock = threading.Lock()
        self._signature: tuple[int, int] | None = None
        self._records: dict[str, KeyRecord] = {}

    def _reload_if_changed(self) -> None:
        try:
            stat = self.path.stat() if self.path.exists() else None
            signature = (stat.st_mtime_ns, stat.st_size) if stat is not None else None
        except OSError:
            signature = None
        if signature == self._signature:
            return
        try:
            items = read_keys_file(self.path)
        except (OSError, ValueError):
            items = []
        self._records = _records_from_dicts(items)
        self._signature = signature

    def authenticate(self, key: str) -> KeyRecord | None:
        if not key:
            return None
        digest = hash_key(key)
        with self._lock:
            self._reload_if_changed()
            for record in self._records.values():
                if hmac.compare_digest(record.key_hash, digest):
                    return record
        return None

    def count(self) -> int:
        with self._lock:
            self._reload_if_changed()
            return len(self._records)


class UsageStore:
    """每 Key 的每日额度与每分钟限流；状态写入 server/usage.json。"""

    def __init__(self, path: Path | None = None):
        self.path = Path(path or config.USAGE_PATH)
        self._lock = threading.Lock()
        self._state: dict[str, dict] = {}
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self._state = {str(k): v for k, v in data.items() if isinstance(v, dict)}
            except (OSError, ValueError):
                self._state = {}

    @staticmethod
    def _today(now: float) -> str:
        return datetime.fromtimestamp(now).date().isoformat()

    def today(self) -> str:
        return self._today(time.time())

    def _entry(self, key_hash: str, now: float) -> dict:
        entry = self._state.get(key_hash)
        if not isinstance(entry, dict):
            entry = {}
        if entry.get("date") != self._today(now):
            entry["date"] = self._today(now)
            entry["used"] = 0
        if not isinstance(entry.get("used"), int):
            entry["used"] = 0
        window_start = entry.get("window_start")
        if not isinstance(window_start, (int, float)) or now - window_start >= 60:
            entry["window_start"] = now
            entry["window_count"] = 0
        if not isinstance(entry.get("window_count"), int):
            entry["window_count"] = 0
        self._state[key_hash] = entry
        return entry

    def consume(self, record: KeyRecord, cost: int = 1, now: float | None = None) -> int:
        """占用一次请求：总是计入每分钟限流，cost 计入每日额度。返回今日已用额度。"""
        now = time.time() if now is None else now
        with self._lock:
            entry = self._entry(record.key_hash, now)
            if entry["window_count"] + 1 > record.rate_limit_per_minute:
                elapsed = now - entry["window_start"]
                retry_after = max(1, int(60 - elapsed) + 1)
                raise RateLimitExceeded(retry_after)
            if cost > 0 and entry["used"] + cost > record.daily_limit:
                raise QuotaExceeded()
            entry["window_count"] += 1
            entry["used"] += cost
            _atomic_write(self.path, self._state)
            return entry["used"]


class RegistrationLimitExceeded(Exception):
    def __init__(self, retry_after: int, reason: str):
        super().__init__(reason)
        self.retry_after = retry_after
        self.reason = reason


def _humanize_seconds(seconds: int) -> str:
    seconds = max(1, int(seconds))
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours} 小时 {minutes} 分钟"
    if minutes:
        return f"{minutes} 分钟"
    return f"{secs} 秒"


class RegistrationStore:
    """读者自助注册的每 IP 限流记录，落盘 server/registrations.json（重启后仍生效）。"""

    WINDOW_MINUTE = 60
    WINDOW_DAY = 86400

    def __init__(self, path: Path | None = None):
        self.path = Path(path or config.REGISTRATIONS_PATH)
        self._lock = threading.Lock()
        self._signature: tuple[int, int] | None = None
        self._state: dict[str, dict] = {}
        self._reload_if_changed()

    def _file_signature(self) -> tuple[int, int] | None:
        try:
            if not self.path.exists():
                return None
            stat = self.path.stat()
            return (stat.st_mtime_ns, stat.st_size)
        except OSError:
            return None

    def _reload_if_changed(self) -> None:
        signature = self._file_signature()
        if signature == self._signature:
            return
        state: dict[str, dict] = {}
        if signature is not None:
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                ips = data.get("ips") if isinstance(data, dict) else None
                if isinstance(ips, dict):
                    state = {str(ip): item for ip, item in ips.items() if isinstance(item, dict)}
            except (OSError, ValueError):
                state = {}
        self._state = state
        self._signature = signature

    def _save(self) -> None:
        _atomic_write(self.path, {"ips": self._state})
        self._signature = self._file_signature()

    def _state_get(self, ip: str) -> dict:
        entry = self._state.get(ip)
        if not isinstance(entry, dict):
            entry = {}
            self._state[ip] = entry
        return entry

    def _pruned(self, ip: str, now: float) -> dict:
        entry = self._state_get(ip)
        entry["requests"] = [
            t
            for t in entry.get("requests", [])
            if isinstance(t, (int, float)) and now - t < self.WINDOW_MINUTE
        ]
        registrations = []
        for item in entry.get("registrations", []):
            if (
                isinstance(item, dict)
                and isinstance(item.get("ts"), (int, float))
                and now - item["ts"] < self.WINDOW_DAY
            ):
                registrations.append({"ts": item["ts"], "name": str(item.get("name") or "")})
        entry["registrations"] = registrations
        return entry

    def reserve(self, ip: str, now: float, *, per_minute: int, per_day: int) -> None:
        """占用一次注册请求：先查每分钟防刷上限，再查每 24 小时可申请 Key 数。超限抛 RegistrationLimitExceeded。"""
        with self._lock:
            self._reload_if_changed()
            entry = self._pruned(ip, now)
            requests = entry["requests"]
            if len(requests) >= per_minute:
                oldest = min(requests)
                retry_after = max(1, int(math.ceil(self.WINDOW_MINUTE - (now - oldest))))
                raise RegistrationLimitExceeded(
                    retry_after,
                    f"注册接口访问过于频繁：同一 IP 每分钟最多 {per_minute} 次，请在 {retry_after} 秒后重试",
                )
            requests.append(now)
            registrations = entry["registrations"]
            if len(registrations) >= per_day:
                self._save()
                oldest = min(item["ts"] for item in registrations)
                retry_after = max(1, int(math.ceil(self.WINDOW_DAY - (now - oldest))))
                raise RegistrationLimitExceeded(
                    retry_after,
                    f"同一 IP 每 24 小时最多申请 {per_day} 个 Key，已申请 {len(registrations)} 个，"
                    f"请在约 {_humanize_seconds(retry_after)}（{retry_after} 秒）后重试",
                )
            self._save()

    def record_registration(self, ip: str, name: str, now: float) -> None:
        with self._lock:
            self._reload_if_changed()
            entry = self._pruned(ip, now)
            entry["registrations"].append({"ts": now, "name": name})
            self._save()
