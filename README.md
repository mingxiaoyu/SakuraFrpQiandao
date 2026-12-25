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

## 验证码流程（由 AI Agent 读图）

签到可能触发 GeeTest 九宫格验证码。本项目只用 Playwright，不配置也不调用外部 OCR/视觉模型 API；无头模式同样可用，由调用该 MCP 工具的 AI Agent 自己看图作答：

1. `sakurafrp_checkin` 遇到验证码时保持浏览器会话存活，返回 `status: "captcha_required"`、`session_id` 和验证码截图（MCP image content）。截图上用红色数字标出可点击候选格子的编号。
2. AI Agent 读取图片，找出与目标/参考图相同的格子，调用 `sakurafrp_submit_captcha(session_id, positions=[...])` 提交编号。
3. 若验证码未通过，工具会返回新的 `captcha_retry` 截图，可继续读图重试；通过后返回最终签到结果并关闭浏览器会话。若验证码通过后页面既没有签到按钮、也没有匹配到已签到提示，会返回 `unknown`（`checked_in: null`）而不是误报 `failed`，并附带页面截图和文本片段供确认。
4. 会话有效期由 `captcha_timeout` 控制，默认 120 秒；可用 `sakurafrp_cancel_checkin` 手动关闭会话。

## 工具

### `sakurafrp_checkin`

登录 `https://www.natfrp.com/user/` 并执行每日签到。出现验证码时返回验证码截图和 `session_id`，等待 AI Agent 调用 `sakurafrp_submit_captcha` 继续。

参数：

| 参数 | 必填 | 说明 |
| --- | --- | --- |
| `username` | 否 | SakuraFrp 账号；留空用 `SAKURAFRP_USER` |
| `password` | 否 | SakuraFrp 密码；留空用 `SAKURAFRP_PASS` |
| `headless` | 否 | 是否无头模式，默认 `false`（可用 `SAKURAFRP_HEADLESS` 配置）；无头模式可由 Agent 读图完成验证码 |
| `captcha_timeout` | 否 | 验证码会话等待 Agent 提交的秒数，默认 `120`（可用 `SAKURAFRP_CAPTCHA_TIMEOUT` 配置） |

### `sakurafrp_submit_captcha`

提交 AI Agent 读图后选择的验证码位置编号。

| 参数 | 必填 | 说明 |
| --- | --- | --- |
| `session_id` | 是 | `sakurafrp_checkin` 返回的验证码会话 ID |
| `positions` | 是 | 截图上红色数字编号数组（1-based），选择所有与目标/参考图匹配的候选格子 |

### `sakurafrp_cancel_checkin`

关闭待处理的验证码会话并退出浏览器。

| 参数 | 必填 | 说明 |
| --- | --- | --- |
| `session_id` | 是 | 要关闭的验证码会话 ID |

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

出现验证码时返回示例（响应同时带 `captcha.png` 图片内容）：

```json
{
  "status": "captcha_required",
  "checked_in": false,
  "message": "出现 GeeTest 验证码。请读取附带验证码截图中的红色编号...",
  "url": "https://www.natfrp.com/user/",
  "session_id": "...",
  "expires_in": 120,
  "captcha": {
    "type": "geetest_grid",
    "image_names": ["captcha.png"],
    "clickable_positions": [1, 2, 3, 4, 5, 6, 7, 8, 9],
    "items": [{"position": 1, "x": 0, "y": 0, "width": 0, "height": 0}],
    "instructions": "..."
  }
}
```

常见 `status`：

- `success`：签到成功
- `already_checked_in`：今日已签到
- `captcha_required`：出现 GeeTest 验证码，等待 AI Agent 读图并调用 `sakurafrp_submit_captcha`
- `captcha_retry`：提交的验证码未通过，附带新截图，继续读图重试
- `invalid_arguments`：提交的 `positions` 为空或超出编号范围
- `session_expired`：验证码会话不存在或等待超过 `captcha_timeout`
- `cancelled`：验证码会话已取消
- `unknown`：无法确认签到结果（未找到签到按钮，也未匹配到已签到提示），`checked_in` 为 `null`，附带页面截图和 `page_text`，不应直接当作失败
- `failed`：已确认签到未完成（签到按钮仍存在）
- `login_failed` / `timeout` / `error`：其他失败原因；带页面截图时同时作为 MCP 图片内容返回
