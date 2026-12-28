from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mcp.server import MCPServer

from src.search import search

server = MCPServer("erjie-knowledge")


@server.tool()
def search_erjie(query: str, limit: int = 5) -> str:
    """检索二阶变量公众号文章。返回标题、发布时间、摘要、命中片段和微信原文链接。"""
    return json.dumps(search(query, limit), ensure_ascii=False, indent=2)


def main() -> None:
    server.run()


if __name__ == "__main__":
    main()
