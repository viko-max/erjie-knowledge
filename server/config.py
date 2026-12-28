from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER_DIR = Path(__file__).resolve().parent

KEYS_PATH = Path(os.environ.get("ERJIE_KEYS_PATH") or (SERVER_DIR / "keys.json"))
USAGE_PATH = Path(os.environ.get("ERJIE_USAGE_PATH") or (SERVER_DIR / "usage.json"))
REGISTRATIONS_PATH = Path(
    os.environ.get("ERJIE_REGISTRATIONS_PATH") or (SERVER_DIR / "registrations.json")
)

HOST = os.environ.get("ERJIE_HOST", "127.0.0.1")
PORT = int(os.environ.get("ERJIE_PORT", "8787"))

# uvicorn proxy_headers 信任的上游地址（同机 Nginx）。默认只信任 127.0.0.1，禁止用 * 信任任意来源。
DEFAULT_FORWARDED_ALLOW_IPS = "127.0.0.1"


def _forwarded_allow_ips() -> str:
    raw = (os.environ.get("ERJIE_FORWARDED_ALLOW_IPS") or "").strip()
    if not raw or "*" in raw:
        return DEFAULT_FORWARDED_ALLOW_IPS
    return raw


FORWARDED_ALLOW_IPS = _forwarded_allow_ips()

API_PREFIX = "/api/v1/knowledge"

DEFAULT_DAILY_LIMIT = 500
DEFAULT_RATE_LIMIT_PER_MINUTE = 30

DEFAULT_SEARCH_LIMIT = 5
MAX_SEARCH_LIMIT = 20
MAX_QUERY_CHARS = 200

DEFAULT_READ_LIMIT = 2000
MAX_READ_LIMIT = 5000

DEFAULT_REGISTER_PER_IP_DAY = 3
DEFAULT_REGISTER_PER_IP_MINUTE = 5
DEFAULT_REGISTER_DAILY_LIMIT = 200
DEFAULT_REGISTER_RATE_LIMIT_PER_MINUTE = 20


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value >= minimum else default


REGISTER_PER_IP_DAY = _env_int("ERJIE_REGISTER_PER_IP_DAY", DEFAULT_REGISTER_PER_IP_DAY)
REGISTER_PER_IP_MINUTE = _env_int("ERJIE_REGISTER_PER_IP_MINUTE", DEFAULT_REGISTER_PER_IP_MINUTE)
REGISTER_DAILY_LIMIT = _env_int("ERJIE_REGISTER_DAILY_LIMIT", DEFAULT_REGISTER_DAILY_LIMIT)
REGISTER_RATE_LIMIT_PER_MINUTE = _env_int(
    "ERJIE_REGISTER_RATE_LIMIT", DEFAULT_REGISTER_RATE_LIMIT_PER_MINUTE
)
