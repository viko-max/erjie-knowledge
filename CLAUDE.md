# 二阶变量知识库

本地检索「二阶变量」公众号已发表文章。查询返回标题、摘要、命中段落和微信原文链接。

## 目录

- `articles/`：原始语料。只允许 `python -m src.sync --ingest` 写入。检索不要改。
- `clean/`、`chunks/`、`index/`：由 `python -m src.build` 生成，构建时整目录重写。
- `index.json`：发表记录目录，不是检索库。
- `src/`：清洗、建库、同步、检索。检索入口只走 `src.search`。embedding 调用只走 `src/embed.py` 的 `encode(texts)`（百度千帆 `/v2/embeddings`，默认模型 `qwen3-embedding-8b`、4096 维，L2 归一化；不再加载 SentenceTransformer）。
- `.env`：放 `QIANFAN_API_KEY`，已加入 `.gitignore`。不打印、不写进代码/文档/日志/报错；异常信息必须先脱敏。
- `server/`：读者侧 HTTP API（FastAPI，入口 `python -m server.api`，前缀 `/api/v1/knowledge`）、读者自助注册（`POST /api/v1/knowledge/register`，按 `request.client.host` 限流——uvicorn `proxy_headers=True` 且 `forwarded_allow_ips` 默认 `127.0.0.1`，可用 `ERJIE_FORWARDED_ALLOW_IPS` 覆盖且禁用 `*`——记录在 `server/registrations.json`）与 Key 管理（`python -m server.keys`）。`server/keys.json`、`server/usage.json`、`server/registrations.json` 不入库。
- `client/`：读者瘦客户端（`erjie` CLI / `erjie mcp` MCP），只通过 HTTP API 访问，禁止 import `src.*`、禁止读取 `articles/`、`index/`、`clean/`、`chunks/`；配置 `ERJIE_API_BASE`，`ERJIE_API_KEY` 可选；未设置时自动向 `/register` 申请并保存到 `~/.erjie/credentials.json`（显式 `ERJIE_API_KEY` 优先）。
- `docs/`：`reader-guide.md` 读者接入（Cursor / OpenCode / 终端），`deploy.md` 云主机部署。
- `.venv/`：本项目虚拟环境。依赖只装在这里。

## 命令

在本目录执行：

```bash
.\.venv\Scripts\python -m src.build
.\.venv\Scripts\python -m src.sync --status
.\.venv\Scripts\python -m src.sync --ingest path.json
.\.venv\Scripts\python -m src.search "国产大模型出海靠什么赚钱"
.\.venv\Scripts\python -m src.mcp_server
.\.venv\Scripts\python -m server.keys add --name reader-demo
.\.venv\Scripts\python -m server.api
.\.venv\Scripts\erjie search "国产大模型出海靠什么赚钱"
```

`--ingest` 写入新文章或更新已删除标记后，默认重建检索库。完成条件：`src.sync --status` 的 `clean` 等于未删除文章数，且 `chunks` 与 sqlite 行数一致。

## 口径

- 已删除文章不进入检索库，服务端 `search` 还会按 `clean/index.json` 白名单与 `index.json` 删除标记二次过滤。
- 播客类文章只用页面文字稿。
- 结果必须带可打开的微信原文链接。
- 新作者写入 `src/clean.py` 的 `AUTHOR_NAMES`，再重建。
- 更换 embedding 模型/后端（默认 `qwen3-embedding-8b`，可选 `qwen3-embedding-4b` / `qwen3-embedding-0.6b`）后必须重建索引并确认 `src.sync --status` healthy；单条文本上限 8k token，切块保持 400–700 字。
- 服务端只返回检索结果与原文分段，不做 RAG / 生成式回答；读者端不接触语料与向量库。
- 自助注册 Key 默认额度（200 次/天、20 次/分钟）低于运营手动 Key（500/30）；明文 Key 只在 `/register` 响应体返回一次，不写进日志、文档或代码；注册按 IP 限流（默认 3 个/24 小时、5 次请求/分钟），状态文件删除后即清零。
