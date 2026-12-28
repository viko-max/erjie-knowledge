from __future__ import annotations

import json

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from client.api import ErjieClient, ErjieError

server = MCPServer("erjie-knowledge")


def _run(method: str, *args, **kwargs) -> str:
    try:
        client = ErjieClient.from_env()
        data = getattr(client, method)(*args, **kwargs)
    except ErjieError as exc:
        raise ToolError(str(exc)) from exc
    return json.dumps(data, ensure_ascii=False, indent=2)


@server.tool()
def find_wechat_articles(query: str, limit: int = 5) -> str:
    """检索「二阶变量」公众号文章。返回标题、发布时间、摘要、命中片段、微信原文链接和文章 ID（aid）。"""
    return _run("search", query, limit)


@server.tool()
def get_article(aid: str) -> str:
    """按文章 ID（find_wechat_articles 返回的 aid）获取元信息：标题、发布时间、摘要、微信原文链接、是否已删除。"""
    return _run("article", aid)


@server.tool()
def read_article(aid: str, offset: int = 0, limit: int = 2000) -> str:
    """按文章 ID 分段读取正文。offset 为起始字符位置，limit 为本次最多返回字符数；按返回的 next_offset 继续读。"""
    return _run("read", aid, offset, limit)


@server.tool()
def get_quota() -> str:
    """查询当前读者 Key 的今日剩余额度和限流配置。"""
    return _run("quota")


def main() -> None:
    server.run()
