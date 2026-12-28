# 二阶变量知识库 · 读者接入说明

读者机器上**不需要**语料、向量库或 torch：客户端只通过 HTTP API 访问服务端，返回标题、摘要、命中片段、微信原文链接和正文分段。

**不需要先申请 Key，装完直接用**：客户端第一次运行且没有设置 `ERJIE_API_KEY` 时，会自动向服务端注册申请一个读者 Key（默认额度 200 次/天、20 次/分钟），保存到本机 `~/.erjie/credentials.json`，之后每次自动带上。

只需要配置服务端地址：

- `ERJIE_API_BASE`：服务端地址。云主机部署后填运营方给你的地址（下文用 `https://kb.example.com` 占位）；不设置时默认本机 `http://127.0.0.1:8787`。
- `ERJIE_API_KEY`（可选）：运营方手动发给你的 Key。**显式设置后优先于本地凭据文件**，不会触发自动注册；不设置就用本地凭据或自动注册。

## 1. 安装客户端

客户端在项目的 `client/` 目录，独立可安装，只依赖 `mcp` 和 Python 标准库（不需要 torch / sentence-transformers）。需要 Python 3.10+。

把 `client/` 目录拷到本机（例如 `~/erjie-client`），然后在 `client/` 目录里执行：

**Windows（PowerShell）**

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e .
```

**macOS / Linux**

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e .
```

安装后得到 `erjie` 命令（Windows 在 `client\.venv\Scripts\erjie.exe`，macOS/Linux 在 `client/.venv/bin/erjie`）。激活虚拟环境后可直接敲 `erjie`。

## 2. 终端使用

设置服务地址后直接运行即可，首次会自动注册：

**PowerShell**

```powershell
$env:ERJIE_API_BASE = "https://kb.example.com"
erjie search "国产大模型出海靠什么赚钱"
erjie article 2247486527_1
erjie read 2247486527_1
erjie read 2247486527_1 --offset 2000 --limit 2000
erjie quota
```

**bash / zsh**

```bash
export ERJIE_API_BASE="https://kb.example.com"
erjie search "国产大模型出海靠什么赚钱"
```

首次自动申请成功时，终端（stderr）会打印一句中文提示，例如：

```
[erjie] 未检测到 ERJIE_API_KEY，已自动申请读者 Key：name=reader-xxxxxx，额度 200 次/天、20 次/分钟，已保存到 C:\Users\you\.erjie\credentials.json，之后会自动使用。
```

- 凭据文件位置：Windows 为 `%USERPROFILE%\.erjie\credentials.json`，macOS / Linux 为 `~/.erjie/credentials.json`。写入时权限尽量收窄（POSIX 下文件 0600、目录 0700；Windows 下用 `icacls` 去掉继承、只保留当前用户）。
- 之后不再重复提示，也不会重复注册，自动读取本地凭据。
- 想重新申请：删除该 `credentials.json`，下次运行会自动再注册一个（受服务端限流：同一 IP 默认每 24 小时最多 3 个 Key、每分钟最多 5 次注册请求，超限会返回带有原因和重试时间的 429 中文提示）。
- 切换 `ERJIE_API_BASE` 到另一个服务地址时，会自动为新地址注册并更新凭据文件。
- 如果显式设置了 `ERJIE_API_KEY`（环境变量），会直接使用它，不读本地文件、不自动注册。

各子命令都支持 `--json` 输出原始 JSON：

| 命令 | 说明 |
| --- | --- |
| `erjie search <query> [--limit 5]` | 检索文章，返回标题、摘要、命中片段、微信原文链接、文章 ID（limit 默认 5，上限 20） |
| `erjie article <aid>` | 按文章 ID 查看元信息（标题、发布时间、摘要、链接、是否已删除） |
| `erjie read <aid> [--offset 0] [--limit 2000]` | 按文章 ID 分段读正文，按返回的 `next_offset` 继续读（limit 上限 5000） |
| `erjie quota` | 查看当前 Key 的今日已用 / 剩余额度和限流配置 |

## 3. Cursor 接入（MCP）

在 Cursor 的 MCP 配置里添加（项目级 `.cursor/mcp.json`，或全局 `~/.cursor/mcp.json`）。把路径替换成你本机 `erjie` 可执行文件的绝对路径：

```json
{
  "mcpServers": {
    "erjie-knowledge": {
      "command": "C:\\Users\\you\\erjie-client\\.venv\\Scripts\\erjie.exe",
      "args": ["mcp"],
      "env": {
        "ERJIE_API_BASE": "https://kb.example.com"
      }
    }
  }
}
```

不需要在配置里写 Key：第一次调用工具时会自动注册，提示输出在 MCP 服务进程的 stderr 日志里，Key 保存在 `%USERPROFILE%\.erjie\credentials.json`。如果运营方手动给了你 Key，可以再加一行 `"ERJIE_API_KEY": "erjie_xxxxxxxxxxxxxxxxxxxxxxxx"`（显式设置优先）。

macOS / Linux 把 `command` 改成 `/Users/you/erjie-client/.venv/bin/erjie`（Windows 路径里的反斜杠在 JSON 中要写成 `\\`）。

配置后 Cursor 的 Agent 会话里可以直接让 AI 检索「二阶变量」文章，例如：“用 erjie 工具查一下 MiniMax 凡人修仙传那篇，给我标题、摘要和原文链接”。

## 4. OpenCode 接入（MCP）

在 OpenCode 配置文件（项目根目录 `opencode.json` 或全局 `~/.config/opencode/opencode.json`）里添加：

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "erjie-knowledge": {
      "type": "local",
      "command": ["C:\\Users\\you\\erjie-client\\.venv\\Scripts\\erjie.exe", "mcp"],
      "environment": {
        "ERJIE_API_BASE": "https://kb.example.com"
      },
      "enabled": true
    }
  }
}
```

macOS / Linux 把 `command` 第一项改成 `/Users/you/erjie-client/.venv/bin/erjie`。同样不需要预先填 Key，首次调用自动注册；如运营方给了 Key，可在 `environment` 里加 `"ERJIE_API_KEY": "erjie_xxxxxxxxxxxxxxxxxxxxxxxx"`。

## 5. MCP 工具

`erjie mcp` 是一个本地 stdio MCP 服务，向 AI 暴露四个工具（全部转发到 `ERJIE_API_BASE`，不会在本地读语料）：

| 工具名 | 参数 | 返回 |
| --- | --- | --- |
| `find_wechat_articles` | `query`、`limit=5` | 标题、发布时间、摘要、命中片段、微信原文链接、文章 ID（`aid`） |
| `get_article` | `aid` | 标题、发布时间、摘要、微信原文链接、是否已删除 |
| `read_article` | `aid`、`offset=0`、`limit=2000` | 该段的 `content`、`total_chars`、`next_offset`、`has_more` |
| `get_quota` | 无 | 今日已用 / 剩余额度 / 限流 |

接口只做检索和原文分段返回，不做 RAG、不生成回答。回答里的引用请使用工具返回的微信原文链接。

## 6. 常见错误

- `自动申请读者 Key 失败（HTTP 429）：同一 IP 每 24 小时最多申请 ... 请在约 ... 后重试`：该网络出口注册太频繁或当天名额用完，按提示等待后重试；也可以找运营方手动要一个 Key 并设置 `ERJIE_API_KEY`。
- `自动申请读者 Key 失败（HTTP 429）：注册接口访问过于频繁...`：同一 IP 每分钟注册请求过多，按提示秒数稍后重试。
- `自动申请读者 Key 失败：无法连接 erjie 知识库服务 ...`：服务没启动或 `ERJIE_API_BASE` 写错（本机测试先确认服务端已启动）。
- `错误: 服务返回错误 401: ...`：Key 无效或已被撤销。删掉本地 `~/.erjie/credentials.json` 后重新运行会自动申请新 Key，或显式设置有效的 `ERJIE_API_KEY`。
- `错误: 服务返回错误 429: ...`：触发了每分钟限流或今日额度用完，稍后再试或联系运营方加额度。
- `错误: 服务返回错误 502: 检索后端 embedding 调用失败...`：服务端调用 embedding 接口失败（上游异常或服务端 Key 配置问题），稍后重试或联系运营方。
- `错误: 无法连接 erjie 知识库服务 http://...（...）...`：服务没启动或 `ERJIE_API_BASE` 写错（本机测试先确认服务端已启动）。
