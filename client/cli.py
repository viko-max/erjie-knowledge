from __future__ import annotations

import argparse
import json
import sys

from client.api import ErjieClient, ErjieError


def _print_json(data: object) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _print_search(data: dict) -> None:
    results = data.get("results") or []
    if not results:
        print("没有找到相关文章。")
        return
    print(f"查询：{data.get('query')}  共 {len(results)} 条\n")
    for index, item in enumerate(results, start=1):
        print(f"{index}. {item.get('title')}")
        print(f"   ID: {item.get('aid')} | 发布时间: {item.get('published_at') or '未知'}")
        digest = item.get("digest") or ""
        if digest:
            print(f"   摘要: {digest}")
        snippet = item.get("snippet") or ""
        if snippet:
            print(f"   片段: {snippet}")
        print(f"   链接: {item.get('link')}")
        print()


def _print_article(item: dict) -> None:
    print(f"标题: {item.get('title')}")
    print(f"ID: {item.get('aid')}")
    print(f"发布时间: {item.get('published_at')}")
    print(f"摘要: {item.get('digest')}")
    print(f"链接: {item.get('link')}")
    print(f"是否已删除: {'是' if item.get('is_deleted') else '否'}")


def _print_read(data: dict) -> None:
    print(f"# {data.get('title')}")
    print(f"ID: {data.get('aid')}  链接: {data.get('link')}")
    print(
        f"分段: offset={data.get('offset')} 本次 {data.get('returned_chars')} 字 / "
        f"全文 {data.get('total_chars')} 字\n"
    )
    print(data.get("content") or "")
    print()
    if data.get("has_more"):
        print(f"[还有后续内容，用 --offset {data.get('next_offset')} 继续阅读]")
    else:
        print("[已读到文章末尾]")


def _print_quota(data: dict) -> None:
    print(f"Key 名称: {data.get('name')}")
    print(f"今日已用: {data.get('used')} / {data.get('daily_limit')}")
    print(f"剩余额度: {data.get('remaining')}")
    print(f"限流: {data.get('rate_limit_per_minute')} 次/分钟")
    print(f"日期: {data.get('date')}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="erjie", description="二阶变量知识库读者客户端（CLI）")
    sub = parser.add_subparsers(dest="command", required=True)

    search = sub.add_parser("search", help="检索文章，返回标题、摘要、命中片段和微信原文链接")
    search.add_argument("query", help="检索词")
    search.add_argument("--limit", type=int, default=5, help="返回条数（默认 5，上限 20）")
    search.add_argument("--json", action="store_true", help="输出原始 JSON")

    article = sub.add_parser("article", help="按文章 ID 获取元信息")
    article.add_argument("aid", help="文章 ID")
    article.add_argument("--json", action="store_true", help="输出原始 JSON")

    read = sub.add_parser("read", help="按文章 ID 分段读取正文")
    read.add_argument("aid", help="文章 ID")
    read.add_argument("--offset", type=int, default=0, help="起始字符位置（默认 0）")
    read.add_argument("--limit", type=int, default=2000, help="本次最多返回字符数（默认 2000，上限 5000）")
    read.add_argument("--json", action="store_true", help="输出原始 JSON")

    quota = sub.add_parser("quota", help="查看当前 Key 的剩余额度")
    quota.add_argument("--json", action="store_true", help="输出原始 JSON")

    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        client = ErjieClient.from_env()
        if args.command == "search":
            data = client.search(args.query, args.limit)
            _print_json(data) if args.json else _print_search(data)
        elif args.command == "article":
            data = client.article(args.aid)
            _print_json(data) if args.json else _print_article(data)
        elif args.command == "read":
            data = client.read(args.aid, args.offset, args.limit)
            _print_json(data) if args.json else _print_read(data)
        elif args.command == "quota":
            data = client.quota()
            _print_json(data) if args.json else _print_quota(data)
        else:
            parser.print_help()
            return 2
    except ErjieError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
    return 0
