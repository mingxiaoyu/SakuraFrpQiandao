# SakuraFrp MCP 签到

用 Playwright 驱动浏览器完成 SakuraFrp 每日签到，以 MCP server 对外提供工具。只用 Playwright 做浏览器自动化，不调用 OpenAI/OCR 等外部服务，也没有邮件和定时任务逻辑。

支持：

- stdio：本地 MCP 客户端直接启动
- streamable-http / sse：Docker 或远程部署，HTTP 远程调用
- 可选 `MCP_API_KEY` Bearer Token 鉴权

## 安装

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m playwright install chromium
```

`playwright_checkin.py` 只通过 Playwright 内置 Chromium 启动浏览器，不读取、不查找、不调用本地 Chrome。

## 本地 MCP 配置（stdio）

stdio server 入口：`server.py`。

```json
{
  "mcpServers": {
    "sakurafrp": {
      "command": "python",
      "args": ["C:\\path\\to\\SakuraFrpQiandao\\server.py"],
      "env": {
        "SAKURAFRP_USER": "your_username",
        "SAKURAFRP_PASS": "your_password",
        "SAKURAFRP_HEADLESS": "false",
        "SAKURAFRP_CAPTCHA_TIMEOUT": "120"
      }
    }
  }
}
```

## Docker 部署（远程 MCP）

复制环境变量文件并修改：

```bash
cp .env.example .env
```

`.env` 至少填写：

```env
SAKURAFRP_USER=your_username
SAKURAFRP_PASS=your_password
MCP_API_KEY=change-me-to-a-long-random-token
MCP_PORT=8000
```

构建并启动：

```bash
docker compose up -d --build
```

也可以直接拉取 GHCR 镜像（`mcp` 分支推送自动发布）：

```bash
docker pull ghcr.io/<owner>/<repo>-mcp:latest
docker run -d --name sakurafrp-mcp --restart unless-stopped \
  -p 8000:8000 --env-file .env ghcr.io/<owner>/<repo>-mcp:latest
```

工作流：`.github/workflows/publish-ghcr.yml`，推送 `mcp` 分支或手动触发后发布 `linux/amd64`/`linux/arm64` 镜像，标签包括 `latest`、分支名 `mcp`、`sha-<short>`，手动触发时还可额外指定一个标签。

镜像名带 `-mcp` 后缀，与 `main` 分支旧工作流推送的 `ghcr.io/<owner>/<repo>` 分开，两个分支各自发布不会互相覆盖 `latest`。

或者直接用 Docker：

```bash
docker build -t sakurafrp-mcp .
docker run -d --name sakurafrp-mcp --restart unless-stopped \
  -p 8000:8000 --env-file .env sakurafrp-mcp
```

远程 MCP 地址：

```text
http://<服务器IP或域名>:8000/mcp
```

健康检查：

```bash
curl http://127.0.0.1:8000/healthz
```

远程 MCP 客户端配置示例（带 Bearer Token）：

```json
{
  "mcpServers": {
    "sakurafrp": {
      "type": "http",
      "url": "http://<服务器IP或域名>:8000/mcp",
      "headers": {
        "Authorization": "Bearer change-me-to-a-long-random-token"
      }
    }
  }
}
```

说明：

- 远程 MCP 客户端只配置 `url` 和 `Authorization`；`SAKURAFRP_USER` / `SAKURAFRP_PASS` 配在部署 MCP 服务器的 `.env` 中，工具调用时不传账号密码
- 工具调用时也可显式传 `username` / `password`，会覆盖服务器环境变量；通常不需要
- 容器默认 `MCP_TRANSPORT=streamable-http`、`MCP_HOST=0.0.0.0`、`MCP_PORT=8000`
- 设置 `MCP_API_KEY` 后，除 `/healthz` 外所有请求需要 `Authorization: Bearer <MCP_API_KEY>`；公网部署务必设置
- 需要旧版 SSE 客户端时，把 `MCP_TRANSPORT` 改为 `sse`，连接地址为 `/sse`
- 需要无状态 HTTP（例如多实例/重启不保留会话）时，设置 `MCP_STATELESS_HTTP=true`
- 容器内默认 `SAKURAFRP_HEADLESS=true`，适合无桌面环境

## 远程部署验证码限制

签到可能触发 GeeTest 九宫格验证码。本项目只用 Playwright，不做验证码识别：

1. 本地 `headless=false` 调用时，浏览器会保持打开并等待 `captcha_timeout` 秒，可手动完成验证码，工具随后刷新页面确认结果。
2. Docker 默认无头模式遇到验证码会立即返回 `captcha_required`，需要人工处理验证码的场景请在有桌面/可交互浏览器的环境以 `SAKURAFRP_HEADLESS=false` 运行。

## 工具

### `sakurafrp_checkin`

登录 `https://www.natfrp.com/user/` 并执行每日签到。

参数：

| 参数 | 必填 | 说明 |
| --- | --- | --- |
| `username` | 否 | SakuraFrp 账号；留空用 `SAKURAFRP_USER` |
| `password` | 否 | SakuraFrp 密码；留空用 `SAKURAFRP_PASS` |
| `headless` | 否 | 是否无头模式，默认 `false`（可用 `SAKURAFRP_HEADLESS` 配置） |
| `captcha_timeout` | 否 | 等待人工完成验证码的秒数，默认 `120`（可用 `SAKURAFRP_CAPTCHA_TIMEOUT` 配置） |

其他环境变量：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `MCP_TRANSPORT` | `stdio` | `stdio` / `streamable-http` / `sse` |
| `MCP_HOST` | `127.0.0.1` | HTTP 监听地址；Dockerfile 设为 `0.0.0.0` |
| `MCP_PORT` | `8000` | HTTP 监听端口 |
| `MCP_API_KEY` | 空 | 可选静态 Bearer Token；为空时不鉴权 |
| `MCP_STATELESS_HTTP` | `false` | streamable-http 是否无状态 |
| `SAKURAFRP_TIMEOUT_MS` | `20000` | Playwright 元素等待超时毫秒数 |
| `SAKURAFRP_LOGIN_URL` | `https://www.natfrp.com/user/` | 登录页地址 |

返回结构示例：

```json
{
  "status": "success",
  "checked_in": true,
  "message": "签到成功。",
  "url": "https://www.natfrp.com/user/"
}
```

常见 `status`：

- `success`：签到成功
- `already_checked_in`：今日已签到
- `captcha_required`：出现 GeeTest 验证码，但当前为无头模式或未设置等待时间
- `captcha_timeout`：等待人工完成验证码超时
- `login_failed` / `timeout` / `error` / `failed`：失败原因，部分结果带失败截图路径
