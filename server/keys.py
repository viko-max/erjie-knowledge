from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime

from server import config
from server.keystore import (
    KeyRecord,
    generate_key,
    hash_key,
    mask_key_prefix,
    read_keys_file,
    write_keys_file,
)


def _today_used() -> dict[str, int]:
    if not config.USAGE_PATH.exists():
        return {}
    try:
        data = json.loads(config.USAGE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    today = datetime.now().date().isoformat()
    used: dict[str, int] = {}
    if isinstance(data, dict):
        for key_hash, entry in data.items():
            if isinstance(entry, dict) and entry.get("date") == today and isinstance(entry.get("used"), int):
                used[str(key_hash)] = entry["used"]
    return used


def cmd_add(args: argparse.Namespace) -> int:
    name = args.name.strip()
    if not name:
        print("错误: --name 不能为空", file=sys.stderr)
        return 1
    if args.daily_limit < 1 or args.rate_limit < 1:
        print("错误: daily-limit 和 rate-limit 必须为正整数", file=sys.stderr)
        return 1
    items = read_keys_file(config.KEYS_PATH)
    if any(str(item.get("name")) == name for item in items):
        print(f"错误: 已存在同名 Key: {name}", file=sys.stderr)
        return 1
    key = generate_key()
    record = KeyRecord(
        name=name,
        key_hash=hash_key(key),
        key_prefix=mask_key_prefix(key),
        daily_limit=args.daily_limit,
        rate_limit_per_minute=args.rate_limit,
        created_at=datetime.now().astimezone().isoformat(timespec="seconds"),
    )
    items.append(
        {
            "name": record.name,
            "key_hash": record.key_hash,
            "key_prefix": record.key_prefix,
            "daily_limit": record.daily_limit,
            "rate_limit_per_minute": record.rate_limit_per_minute,
            "created_at": record.created_at,
        }
    )
    write_keys_file(config.KEYS_PATH, items)
    print("已创建 Key（明文只显示这一次，请立即保存；服务端只存 sha256）:")
    print(f"  name:  {record.name}")
    print(f"  key:   {key}")
    print(f"  额度:  {record.daily_limit} 次/天，限流 {record.rate_limit_per_minute} 次/分钟")
    print(f"已写入: {config.KEYS_PATH}")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    items = read_keys_file(config.KEYS_PATH)
    if not items:
        print(f"尚未配置任何 Key（{config.KEYS_PATH}）。用 add 子命令创建。")
        return 0
    used_map = _today_used()
    print(f"Keys 文件: {config.KEYS_PATH}")
    for item in items:
        key_hash = str(item.get("key_hash", ""))
        used = used_map.get(key_hash, 0)
        daily_limit = int(item.get("daily_limit", config.DEFAULT_DAILY_LIMIT))
        print(
            f"- {item.get('name')} | 前缀 {item.get('key_prefix')}... | 今日已用 {used}/{daily_limit} "
            f"| {item.get('rate_limit_per_minute')} 次/分钟 | 创建于 {item.get('created_at')}"
        )
    return 0


def cmd_revoke(args: argparse.Namespace) -> int:
    name = args.name.strip()
    items = read_keys_file(config.KEYS_PATH)
    kept = [item for item in items if str(item.get("name")) != name]
    if len(kept) == len(items):
        print(f"错误: 找不到 Key: {name}", file=sys.stderr)
        return 1
    write_keys_file(config.KEYS_PATH, kept)
    print(f"已撤销 Key: {name}")
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="管理二阶变量知识库 API 的读者 Key")
    sub = parser.add_subparsers(dest="command", required=True)

    add = sub.add_parser("add", help="生成一个新 Key（明文只打印一次）")
    add.add_argument("--name", required=True, help="读者/用途标识，例如 reader-zhang")
    add.add_argument("--daily-limit", type=int, default=config.DEFAULT_DAILY_LIMIT, help="每日额度上限")
    add.add_argument("--rate-limit", type=int, default=config.DEFAULT_RATE_LIMIT_PER_MINUTE, help="每分钟限流")
    add.set_defaults(func=cmd_add)

    lst = sub.add_parser("list", help="列出已有 Key（只显示前缀）与今日用量")
    lst.set_defaults(func=cmd_list)

    revoke = sub.add_parser("revoke", help="按名称撤销 Key")
    revoke.add_argument("--name", required=True, help="要撤销的 Key 名称")
    revoke.set_defaults(func=cmd_revoke)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
