# 迁机备注：过渡环境 → 公司服务器

## 一句话

现在跑在过渡机 `191.40.37.86`（RainYun 海外节点）上，只为把端到端链路跑通。终点是公司自己的服务器。本文件记录换机器时要改什么，免得重新摸索。

## 过渡机上现在的样子

| 项 | 值 |
|---|---|
| 系统 | Ubuntu 24.04.1，Python 3.12.3，nginx 1.24 |
| 应用目录 | `/opt/erjie-knowledge`（代码 + 语料 + 索引 + `.venv`） |
| 服务 | systemd `erjie-knowledge.service`，跑 `python -m server.api`，监听 `127.0.0.1:8787` |
| 反代 | nginx 站点 `erjie-knowledge`，监听 **8443** |
| 证书 | 复用现有 `prompt-library` 的 Let's Encrypt **IP 证书**（`/var/lib/prompt-library-tls/config/live/prompt-library-ip/`），由 `prompt-library-cert-renew.timer` 自动续期 |
| 环境变量 | `/opt/erjie-knowledge/.env`，只有 `QIANFAN_API_KEY`，权限 600 |
| 读者地址 | `https://191.40.37.86:8443` |
| 没动的东西 | `prompt-library` 站点配置、8766 上的 vision 服务 |

## 实测结果（2026-12-29，从外网）

- health 200；无 Key 调 search 返回 401
- 无 Key 调 `/register` 成功，拿到读者 Key（200 次/天，20 次/分钟）
- 三条真实查询首条都正确，带微信原文链接
- 读者客户端在没有任何 Key 的情况下自动申请并检索成功
- 延迟 2.0–2.2 秒。其中 1.65 秒是纯网络往返（401 那次不做任何计算），其余是服务端调千帆加本地检索

## 换到公司服务器要改的

| 项 | 过渡机 | 公司服务器 |
|---|---|---|
| 服务器位置 | 巴西 | 建议放国内：读者访问和调用千帆（国内 API）都更快 |
| 证书 | 复用别人的 IP 证书 | 有域名：certbot 申请域名证书。没有域名：Let's Encrypt 的 IP 证书，必须用 `shortlived` 配置（160 小时有效期），续期要全自动 |
| nginx 端口 | 8443（443 被 prompt-library 占用） | 有域名就可以直接用 443 |
| nginx `server_name` | 191.40.37.86 | 域名或新 IP |
| 证书路径 | `/var/lib/prompt-library-tls/...` | 新服务器自己的路径 |
| 应用目录 | `/opt/erjie-knowledge` | 按公司规范改，systemd 单元里的 `WorkingDirectory` 和 `ExecStart` 跟着改 |
| `.env` | 手工放的 | 重新放，不要进 git |
| 防火墙 | ufw 未启用 | 放行 22 和 443（或 8443） |
| 读者地址 | `https://191.40.37.86:8443` | 新地址，读者客户端的 `ERJIE_API_BASE` 要跟着改 |

## 部署步骤

1. 解包：`tar -xzf erjie-deploy.tar.gz`，得到 `erjie-knowledge/`
2. 建虚拟环境装依赖：`python3 -m venv .venv && ./.venv/bin/pip install -r requirements.txt`
3. 放 `.env`：复制 `deploy/env.example` 为 `.env`，填 `QIANFAN_API_KEY`，`chmod 600 .env`
4. 改 `deploy/erjie-knowledge.service` 里的路径，复制到 `/etc/systemd/system/`，然后 `systemctl daemon-reload && systemctl enable --now erjie-knowledge`
5. 改 `deploy/nginx-8443.conf` 里的证书路径、`server_name`、端口，复制到 `/etc/nginx/sites-available/` 并软链到 `sites-enabled/`，然后 `nginx -t && systemctl reload nginx`
6. 从外网验证：`GET /api/v1/knowledge/health`、`POST /register`、`POST /search`

## 索引要不要重建

不用。`index/` 里是已经算好的 4096 维向量（qwen3-embedding-8b），直接拷贝即可。只有换了 embedding 模型（`ERJIE_EMBED_MODEL`）才需要 `python -m src.build` 重建。

## 读者端

读者装 `client/`，设置 `ERJIE_API_BASE` 指向服务地址即可，不需要 Key——第一次运行会自动向 `/register` 申请并存到 `~/.erjie/credentials.json`。显式设置 `ERJIE_API_KEY` 时优先用它。

## 还没做 / 已知限制

- 新文章入库要手动：`python -m src.sync --ingest <json>`，没有自动同步
- 千帆 429 / 5xx / 超时的退避重试写了，但没有实测过
- 读者 Key 存在 `server/keys.json`（只存 sha256），注册记录在 `server/registrations.json`。这两个文件不进 git；迁机时如果想保留已有读者 Key 和注册限流状态，要单独拷
- 服务端依赖 `fastapi` / `uvicorn` / `jieba` / `numpy` / `mcp`，不再需要 torch
