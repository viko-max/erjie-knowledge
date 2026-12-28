# 二阶变量知识库 API · 云主机部署说明

只写步骤，不包含任何真实服务器地址或真实 Key。服务端是标准 FastAPI + uvicorn 应用，Linux / Windows 均可运行；下面以 Ubuntu 22.04 为例。

## 1. 准备文件

在云主机上准备项目目录（示例 `/opt/erjie-knowledge`），需要包含：

- `requirements.txt`、`src/`、`server/`
- 已构建好的语料与索引：`articles/`、`clean/`、`chunks/`、`index/`、`index.json`

可以直接把本机跑通后的整个项目目录同步上去，但**不要同步** `.venv/`、`.env`、`server/keys.json`、`server/usage.json`、`server/registrations.json`。索引必须是用当前模型构建的：`index/meta.json` 应为 `"model": "qwen3-embedding-8b"`、`"vector_dim": 4096`（`index/vectors.npy` 约 11.4MB）。

## 2. 安装依赖

```bash
cd /opt/erjie-knowledge
python3 -m venv .venv
.venv/bin/python -m pip install -U pip
.venv/bin/python -m pip install -r requirements.txt
```

依赖只有 jieba、numpy、mcp、fastapi、uvicorn，**不需要 torch / sentence-transformers**，也不需要下载本地模型。

## 3. 配置千帆 embedding Key

Embedding 走百度千帆接口 `POST https://qianfan.baidubce.com/v2/embeddings`，云主机必须配置 `QIANFAN_API_KEY`，并且要能出网访问 `qianfan.baidubce.com`。在项目根创建 `.env`：

```bash
cd /opt/erjie-knowledge
cat > .env <<'EOF'
QIANFAN_API_KEY=你的千帆APIKey
EOF
chmod 600 .env
```

- Key 只写进 `.env` 或进程环境变量，不要写进代码、文档、命令行参数或日志；`.env` 已在 `.gitignore` 中，不会随代码同步。
- 环境变量 `QIANFAN_API_KEY` 优先于 `.env`。
- 默认模型 `qwen3-embedding-8b`（4096 维）；可用 `ERJIE_EMBED_MODEL`（可选 `qwen3-embedding-8b` / `qwen3-embedding-4b` / `qwen3-embedding-0.6b`）和 `ERJIE_EMBED_BASE_URL` 覆盖。**换模型后必须重建索引**（维度会变），否则服务启动会因索引模型/维度不一致而报错。
- 千帆计费参考：官方「模型服务计费」页，Qwen3-Embedding 0.6B / 4B / 8B 推理输入均为 0.5 元/百万 tokens。
- 每次 `/search` 会实时调用一次千帆 embedding 接口；接口超时或报错时 API 返回 502 和明确错误详情（不会静默返回空结果）。

## 4. 验证或重建索引

```bash
cd /opt/erjie-knowledge
.venv/bin/python -m src.sync --status
```

应返回 `"healthy": true`（85 篇有效文章、694 块）。如果 `index/` 缺失、或 `index/meta.json` 的模型/维度与当前配置不一致，在云主机上用同一个 Key 重建（694 块约 44 次请求，耗时数分钟，会消耗少量 token）：

```bash
.venv/bin/python -m src.build
```

也可以在能联网的本机先 `python -m src.build`，再把生成的 `index/` 整目录同步到云主机。

## 5. 读者 Key：自助注册与手动管理

### 读者自助注册（默认开启）

读者不需要运营方手动发 Key：客户端第一次运行且未设置 `ERJIE_API_KEY` 时，会自动调用 `POST /api/v1/knowledge/register`，把拿到的 Key 存到读者本机 `~/.erjie/credentials.json`。

- 端点不需要鉴权；成功返回明文 `key`（只在这次响应体里出现一次，服务端只在 `server/keys.json` 存 sha256，日志不记录明文 Key）、`name`（随机短码，如 `reader-a1b2c3`，不使用 IP）、`daily_limit`、`rate_limit_per_minute`。
- 自助注册 Key 默认额度低于运营手动 Key：`daily_limit=200`、`rate_limit_per_minute=20`。
- 按客户端 IP 限制：每 24 小时最多 3 个 Key；注册端点自身每分钟最多 5 次请求。超限返回 429，`detail` 写明原因和重试时间，并带 `Retry-After` 响应头。
- 限流记录落盘到 `server/registrations.json`（已加入 `.gitignore`，只含 IP、请求时间戳和注册的 Key 名称，不含明文 Key），服务重启后限流仍然有效；删除该文件可清零（运行中删除会在下次请求生效）。
- 已有 Key（包括手动加的）鉴权逻辑不变，照常可用。

注册相关环境变量（可在 systemd unit 或 `.env` 里设置，修改后重启服务生效）：

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `ERJIE_REGISTER_PER_IP_DAY` | `3` | 每个 IP 每 24 小时最多可自助注册的 Key 数 |
| `ERJIE_REGISTER_PER_IP_MINUTE` | `5` | 注册端点每个 IP 每分钟最多请求次数 |
| `ERJIE_REGISTER_DAILY_LIMIT` | `200` | 自助注册 Key 的每日调用额度 |
| `ERJIE_REGISTER_RATE_LIMIT` | `20` | 自助注册 Key 的每分钟限流 |
| `ERJIE_FORWARDED_ALLOW_IPS` | `127.0.0.1` | uvicorn `proxy_headers` 信任的上游地址（逗号分隔多个）。默认只信任同机 Nginx；**不要设成 `*`**（含 `*` 会被忽略并回退为 `127.0.0.1`），否则任意客户端都能伪造 `X-Forwarded-For` 绕过 IP 限流 |

服务端启动时以 `proxy_headers=True`、`forwarded_allow_ips=ERJIE_FORWARDED_ALLOW_IPS` 运行 uvicorn：只有直连来源在信任列表内（默认同机 `127.0.0.1`）时，uvicorn 才会用 `X-Forwarded-For` 覆盖 `request.client.host`；`/register` 的每 IP 限流直接使用 `request.client.host`，不再自行解析请求头，避免绕过信任范围伪造 IP。Nginx 反代（`proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;`）后即可拿到读者真实 IP；若反代在另一台主机/容器，把 `ERJIE_FORWARDED_ALLOW_IPS` 设为那台反代的内网 IP；不走反代直接暴露端口时保持默认即可，客户端自带的 `X-Forwarded-For` 不会生效。

### 手动管理 Key（运营发放 / 更高额度）

Key 列表在 `server/keys.json`（已加入 `.gitignore`，服务端只存 Key 的 sha256，不存明文）。用命令行工具管理：

```bash
cd /opt/erjie-knowledge
.venv/bin/python -m server.keys add --name reader-zhang --daily-limit 500 --rate-limit 30
.venv/bin/python -m server.keys list
.venv/bin/python -m server.keys revoke --name reader-zhang
```

`add` 会生成形如 `erjie_...` 的 Key 并**只在终端显示一次**，通过私密渠道发给读者，不要写进代码、文档或仓库。`keys.json` 建议收紧权限：

```bash
chmod 600 server/keys.json
```

运行中的服务会自动检测 `keys.json` 变化，加/撤 Key 不需要重启；`usage.json` 记录每个 Key 当日已用额度和限流窗口（删除该文件即清零当日用量）。

## 6. 启动服务

前台试跑（默认监听 `127.0.0.1:8787`，环境变量 `ERJIE_HOST` / `ERJIE_PORT` 可覆盖）：

```bash
cd /opt/erjie-knowledge
ERJIE_HOST=0.0.0.0 ERJIE_PORT=8787 .venv/bin/python -m server.api
```

启动日志出现「索引就绪 ...」和「服务就绪」后再接流量；启动时会校验 `index/meta.json` 与 `vectors.npy`、`QIANFAN_API_KEY` 是否就绪，不加载本地模型。API 前缀 `/api/v1/knowledge`：

- `POST /api/v1/knowledge/register`（无需 Key，读者自助申请 Key，按 IP 限流）
- `GET  /api/v1/knowledge/health`（无需 Key）
- `POST /api/v1/knowledge/search`（JSON：`{"query": "...", "limit": 5}`）
- `GET  /api/v1/knowledge/article/{aid}`
- `GET  /api/v1/knowledge/read/{aid}?offset=0&limit=2000`
- `GET  /api/v1/knowledge/quota`

除 health 和 register 外都需要请求头 `Authorization: Bearer <key>`。

### 用 systemd 托管

新建 `/etc/systemd/system/erjie-api.service`：

```ini
[Unit]
Description=Erjie knowledge API
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=www-data
WorkingDirectory=/opt/erjie-knowledge
EnvironmentFile=/opt/erjie-knowledge/.env
Environment=ERJIE_HOST=127.0.0.1
Environment=ERJIE_PORT=8787
Environment=ERJIE_REGISTER_PER_IP_DAY=3
Environment=ERJIE_REGISTER_PER_IP_MINUTE=5
Environment=ERJIE_REGISTER_DAILY_LIMIT=200
Environment=ERJIE_REGISTER_RATE_LIMIT=20
Environment=ERJIE_FORWARDED_ALLOW_IPS=127.0.0.1
Environment=PYTHONUNBUFFERED=1
ExecStart=/opt/erjie-knowledge/.venv/bin/python -m server.api
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

`EnvironmentFile` 读取 `.env` 里的 `QIANFAN_API_KEY=...`（systemd 会按 KEY=VALUE 解析，文件权限保持 600、属主设为运行用户）。不要用 `Environment=QIANFAN_API_KEY=...` 把 Key 明文写进 unit 文件。上表的注册限流环境变量可按需修改，删掉某行则用默认值。服务运行时会写入 `server/keys.json`、`server/usage.json`、`server/registrations.json`，确保运行用户对 `server/` 目录有写权限（如 `chown -R www-data:www-data /opt/erjie-knowledge/server`）。

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now erjie-api
sudo systemctl status erjie-api
journalctl -u erjie-api -f
```

上面只监听本机 `127.0.0.1:8787`，公网访问请在前面加 Nginx / Caddy 做 HTTPS 反向代理（**不要用明文 HTTP 传 Key**），并在安全组只放行 443。Nginx 片段示例：

```nginx
server {
    listen 443 ssl;
    server_name kb.example.com;
    # ssl_certificate / ssl_certificate_key 按你的证书配置
    location / {
        proxy_pass http://127.0.0.1:8787;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_read_timeout 150s;
    }
}
```

`X-Forwarded-For` 这一行必须保留：uvicorn 在 `ERJIE_FORWARDED_ALLOW_IPS`（默认 `127.0.0.1`）信任范围内才会据此设置 `request.client.host`，`/register` 的 IP 限流依赖它。不要用 `X-Real-IP` 替代。

如果不用 Nginx、直接让服务监听公网，把 `ERJIE_HOST` 改成 `0.0.0.0` 并放行对应端口即可（不推荐，Key 会明文传输）。

## 7. 重启与更新

```bash
sudo systemctl restart erjie-api      # 重启（改了环境变量、更新了代码/索引后执行）
sudo systemctl stop erjie-api         # 停止
journalctl -u erjie-api -n 100 --no-pager   # 看最近日志
```

- 加 / 撤 Key、查今日用量：只运行 `server.keys` 工具，不用重启（自助注册的 Key 也可以在这里 `list` / `revoke`）。
- 清零自助注册限流：删除 `server/registrations.json` 即可（运行中删除会在下次注册请求时生效，不需要重启）。
- 更新语料：`.venv/bin/python -m src.sync --ingest path.json`（会重建索引，需要 `QIANFAN_API_KEY`），然后重启服务。
- 更换 embedding 模型/后端或修改 `ERJIE_EMBED_MODEL` 后：`.venv/bin/python -m src.build` 重建索引，再重启服务。

## 8. 验收命令

```bash
curl -s http://127.0.0.1:8787/api/v1/knowledge/health
curl -s -o /dev/null -w "%{http_code}\n" -X POST http://127.0.0.1:8787/api/v1/knowledge/search \
  -H "Content-Type: application/json" -d '{"query":"MiniMax 凡人修仙传"}'
curl -s -X POST http://127.0.0.1:8787/api/v1/knowledge/search \
  -H "Authorization: Bearer erjie_xxxxxxxxxxxxxxxxxxxxxxxx" \
  -H "Content-Type: application/json" -d '{"query":"MiniMax 凡人修仙传","limit":3}'
```

自助注册验收（无需任何请求头，响应体里的明文 Key 只在这里返回一次）：

```bash
curl -s -X POST http://127.0.0.1:8787/api/v1/knowledge/register
```

预期：返回 200 和 `{"key": "...", "name": "reader-xxxxxx", "daily_limit": 200, "rate_limit_per_minute": 20}`；同一 IP 超过注册上限返回 429 且 `detail` 写明原因与重试时间。

验证按真实客户端 IP 计数（本机模拟 Nginx 转发；服务端需以 `python -m server.api` 启动，已启用 `proxy_headers=True`、`forwarded_allow_ips=127.0.0.1`）：

```bash
for i in 1 2 3 4; do
  curl -s -o /dev/null -w "%{http_code}\n" -X POST http://127.0.0.1:8787/api/v1/knowledge/register \
    -H "X-Forwarded-For: 203.0.113.9"
done
```

预期：前 3 次 200、第 4 次 429（`同一 IP 每 24 小时最多申请 3 个 Key`），`server/registrations.json` 中记录的是 `203.0.113.9` 而不是 `127.0.0.1`；不带 `X-Forwarded-For` 的本机请求单独按 `127.0.0.1` 计数，互不影响。

预期：health 返回 200 JSON（含 `model: qwen3-embedding-8b`、`vector_dim: 4096`）；无 Key 的 search 返回 401；带 Key 返回 `results` 列表且每条带微信原文链接；embedding 接口异常时返回 502 且 `detail` 写明原因。
