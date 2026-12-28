# 二阶变量公众号知识库

本地检索「二阶变量」已发表文章。查询返回标题、摘要、命中段落和微信原文链接。

> 本仓库只包含代码与文档，不包含语料（`articles/`、`clean/`、`chunks/`、`corpus.*`）与向量索引（`index/`、`index.json`）。要跑本地检索需自行准备语料后执行 `python -m src.sync --ingest` 与 `python -m src.build`；只用读者客户端（`client/`）不需要语料，指向已部署的服务即可。

## 使用

首次使用在项目根目录创建 `.env`（已加入 `.gitignore`，不要提交、不要外传）：

```bash
QIANFAN_API_KEY=你的千帆APIKey
```

```bash
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m src.build
.\.venv\Scripts\python -m src.sync --status
.\.venv\Scripts\python -m src.search "国产大模型出海靠什么赚钱"
```

- Embedding 后端：百度千帆 `POST https://qianfan.baidubce.com/v2/embeddings`，默认模型 `qwen3-embedding-8b`（4096 维，L2 归一化后入库）。模型名和地址可用 `ERJIE_EMBED_MODEL` / `ERJIE_EMBED_BASE_URL` 覆盖；Key 优先读环境变量 `QIANFAN_API_KEY`，未设置时读项目根 `.env`。
- 调用集中在 `src/embed.py` 的 `encode(texts)`：每批最多 16 条、单次请求超时 30 秒、失败按指数退避重试 3 次，失败抛 `EmbeddingError` 子类（报错信息已脱敏，不含 Key），不会返回空数组。切块保持 400–700 字（单条上限 8k token，无需截断）。
- 更换 embedding 模型或后端后必须运行 `python -m src.build` 重建索引（`index/meta.json` 记录 model / vector_dim）。
- 计费参考：千帆官方「模型服务计费」页，Qwen3-Embedding 0.6B / 4B / 8B 推理输入均为 0.5 元/百万 tokens。

新文章 JSON 写入检索库：

```bash
.\.venv\Scripts\python -m src.sync --ingest path.json
```

MCP 入口：`python -m src.mcp_server`，工具名 `search_erjie`。配置见 `.cursor/mcp.json`。

依赖只安装在本目录的 `.venv` 中；不再依赖 sentence-transformers / torch。

## 读者侧（服务端 API + 瘦客户端）

- 服务端：`python -m server.api`（默认 `127.0.0.1:8787`，FastAPI + uvicorn；环境变量 `ERJIE_HOST` / `ERJIE_PORT`；开启 `proxy_headers=True`，默认只信任同机反代 `127.0.0.1`，可用 `ERJIE_FORWARDED_ALLOW_IPS` 覆盖，不要用 `*`）。启动时只检查索引（`vectors.npy` 维度与 `index/meta.json` 一致）和 `QIANFAN_API_KEY` 是否已配置，不加载本地模型；每次 `search` 调用一次千帆 embedding 接口，接口失败返回 502 和明确错误详情，不会静默返回空结果。
- Key 管理：读者可自助申请——`POST /api/v1/knowledge/register`（无需 Key，按 IP 限流，默认每 IP 每 24 小时 3 个、每分钟 5 次，注册 Key 默认 200 次/天、20 次/分钟；限流记录在 `server/registrations.json`，环境变量见 `docs/deploy.md`）；运营也可用 `python -m server.keys add --name <读者名>`、`list`、`revoke --name <读者名>` 手动管理。Key 列表在 `server/keys.json`（不入库，只存 sha256），用量状态在 `server/usage.json`。
- 读者客户端在 `client/`，只走 HTTP API，不 import `src.*`、不读本地语料/索引。安装：`pip install -e ./client`，得到 `erjie` 命令（`erjie search|article|read|quota`、`erjie mcp`）；只需配置 `ERJIE_API_BASE`，未设置 `ERJIE_API_KEY` 时首次使用会自动向 `/register` 申请 Key 并保存到 `~/.erjie/credentials.json`，之后自动带上；显式设置 `ERJIE_API_KEY` 时优先使用它。
- 接入说明（Cursor / OpenCode / 终端）：`docs/reader-guide.md`
- 云主机部署说明：`docs/deploy.md`
