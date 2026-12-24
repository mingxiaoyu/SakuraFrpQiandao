# SakuraFrp MCP 签到

用 Playwright 驱动浏览器完成 SakuraFrp 每日签到，以 MCP server（stdio）对外提供工具。只用 Playwright 做浏览器自动化，不调用 OpenAI/OCR 等外部服务，也没有邮件和定时任务逻辑。

## 安装

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m playwright install chromium
```

如果本机已有 Chrome，可跳过 `playwright install chromium`，通过 `CHROME_BINARY_PATH` 指定：

```env
CHROME_BINARY_PATH=C:\Program Files\Google\Chrome\Application\chrome.exe
```

## MCP 配置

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
| `SAKURAFRP_TIMEOUT_MS` | `20000` | Playwright 元素等待超时毫秒数 |
| `SAKURAFRP_LOGIN_URL` | `https://www.natfrp.com/user/` | 登录页地址 |
| `CHROME_BINARY_PATH` | 自动查找 | 指定 Chrome/Chromium 可执行文件 |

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

## 验证码说明

签到可能触发 GeeTest 九宫格验证码。本项目只用 Playwright，不做验证码识别：

1. 保持 `headless=false`。
2. 工具调用后浏览器会保持打开并等待 `captcha_timeout` 秒。
3. 在浏览器里手动完成验证码，工具会刷新页面确认签到结果。

无头模式遇到验证码会立即返回 `captcha_required`，不会伪装成功。
