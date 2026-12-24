"""Playwright-driven SakuraFrp check-in flow."""

from __future__ import annotations

import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from playwright.async_api import (
    Browser,
    Error as PlaywrightError,
    Page,
    TimeoutError as PlaywrightTimeoutError,
    async_playwright,
)

from config import Settings

CHECKIN_BUTTON_TEXT = "点击这里签到"
CHECKED_TEXT = "今天已经签到过啦"
CAPTCHA_SELECTOR = ".geetest_tip_img, .geetest_panel, .geetest_item"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)


def _resolve_chrome_path(configured: str | None) -> str | None:
    if configured and os.path.exists(configured):
        return configured

    for executable in ("google-chrome", "google-chrome-stable", "chrome", "chromium"):
        found = shutil.which(executable)
        if found:
            return found

    candidates = [
        Path(os.environ.get("PROGRAMFILES", "")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
    ]
    for candidate in candidates:
        if str(candidate) and candidate.is_file():
            return str(candidate)
    return None


async def _screenshot(page: Page, name: str) -> str | None:
    target = Path(tempfile.gettempdir()) / "sakurafrp-mcp" / name
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        await page.screenshot(path=str(target), full_page=True)
        return str(target)
    except Exception:
        return None


async def _is_visible(page: Page, selector: str) -> bool:
    try:
        locator = page.locator(selector).first
        return await locator.is_visible()
    except PlaywrightError:
        return False


async def _text_visible(page: Page, selector: str, text: str) -> bool:
    try:
        locator = page.locator(selector, has_text=text).first
        return await locator.is_visible()
    except PlaywrightError:
        return False


async def _dismiss_age_gate(page: Page) -> None:
    try:
        confirm = page.locator("div.yes a", has_text="是，我已满18岁").first
        await confirm.wait_for(state="visible", timeout=3_000)
        await confirm.click()
        await page.wait_for_timeout(1_500)
    except PlaywrightTimeoutError:
        pass


async def _login(page: Page, settings: Settings) -> dict[str, Any] | None:
    await page.goto(settings.login_url, wait_until="domcontentloaded")

    username = page.locator("#username")
    password = page.locator("#password")
    login_button = page.locator("#login")

    try:
        await username.wait_for(state="visible", timeout=settings.timeout_ms)
        await password.wait_for(state="visible", timeout=settings.timeout_ms)
    except PlaywrightTimeoutError:
        # Possibly already authenticated in a reused page/session.
        return None

    await username.fill(settings.username)
    await password.fill(settings.password)
    await login_button.wait_for(state="visible", timeout=settings.timeout_ms)
    await login_button.click()

    deadline = time.monotonic() + min(settings.timeout_ms / 1000, 20.0)
    while time.monotonic() < deadline:
        await page.wait_for_timeout(500)
        if not await _is_visible(page, "#username"):
            await page.wait_for_timeout(1_500)
            return None

    shot = await _screenshot(page, "login_failed.png")
    return {
        "status": "login_failed",
        "message": "SakuraFrp 登录失败：登录表单仍停留在页面上，请检查账号密码或页面变化。",
        "url": page.url,
        "screenshot": shot,
    }


async def _final_status(page: Page, settings: Settings) -> dict[str, Any]:
    if await _text_visible(page, "p", CHECKED_TEXT):
        return {
            "status": "success",
            "checked_in": True,
            "message": "签到成功。",
            "url": page.url,
        }

    try:
        await page.locator("button", has_text=CHECKIN_BUTTON_TEXT).first.wait_for(
            state="visible", timeout=3_000
        )
        shot = await _screenshot(page, "checkin_not_completed.png")
        return {
            "status": "failed",
            "checked_in": False,
            "message": "签到按钮仍存在，签到未完成（验证码可能未通过）。",
            "url": page.url,
            "screenshot": shot,
        }
    except PlaywrightTimeoutError:
        if await _text_visible(page, "p", CHECKED_TEXT):
            return {
                "status": "success",
                "checked_in": True,
                "message": "签到成功。",
                "url": page.url,
            }
        shot = await _screenshot(page, "checkin_unknown.png")
        return {
            "status": "failed",
            "checked_in": False,
            "message": "无法确认签到结果：未找到签到按钮或已签到提示。",
            "url": page.url,
            "screenshot": shot,
        }


async def _wait_for_captcha_or_result(
    page: Page, settings: Settings
) -> dict[str, Any] | None:
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if await _text_visible(page, "p", CHECKED_TEXT):
            return {
                "status": "success",
                "checked_in": True,
                "message": "签到成功。",
                "url": page.url,
            }
        if await _is_visible(page, CAPTCHA_SELECTOR):
            return None
        await page.wait_for_timeout(500)
    return None


async def _handle_captcha(page: Page, settings: Settings) -> dict[str, Any]:
    if not await _is_visible(page, CAPTCHA_SELECTOR):
        await page.reload(wait_until="domcontentloaded")
        await page.wait_for_timeout(2_000)
        return await _final_status(page, settings)

    if settings.headless:
        shot = await _screenshot(page, "captcha_required.png")
        return {
            "status": "captcha_required",
            "checked_in": False,
            "message": (
                "出现 GeeTest 验证码。本项目只用 Playwright，不调用外部识别服务；"
                "请以 headless=false 调用，并设置 captcha_timeout 留出人工完成时间。"
            ),
            "url": page.url,
            "screenshot": shot,
        }

    if settings.captcha_timeout <= 0:
        shot = await _screenshot(page, "captcha_required.png")
        return {
            "status": "captcha_required",
            "checked_in": False,
            "message": "出现 GeeTest 验证码，但 captcha_timeout=0，未等待人工处理。",
            "url": page.url,
            "screenshot": shot,
        }

    deadline = time.monotonic() + settings.captcha_timeout
    captcha_was_visible = True
    while time.monotonic() < deadline:
        await page.wait_for_timeout(1_000)
        if await _text_visible(page, "p", CHECKED_TEXT):
            return {
                "status": "success",
                "checked_in": True,
                "message": "签到成功。",
                "url": page.url,
            }
        captcha_visible = await _is_visible(page, CAPTCHA_SELECTOR)
        if captcha_was_visible and not captcha_visible:
            # The widget closed: give SakuraFrp a moment to finish, then verify
            # by reloading the page and checking the persisted daily state.
            await page.wait_for_timeout(2_000)
            if await _text_visible(page, "p", CHECKED_TEXT):
                return {
                    "status": "success",
                    "checked_in": True,
                    "message": "签到成功。",
                    "url": page.url,
                }
            await page.reload(wait_until="domcontentloaded")
            await page.wait_for_timeout(2_000)
            return await _final_status(page, settings)
        captcha_was_visible = captcha_visible

    shot = await _screenshot(page, "captcha_timeout.png")
    return {
        "status": "captcha_timeout",
        "checked_in": False,
        "message": f"等待人工完成验证码超时（{settings.captcha_timeout} 秒）。",
        "url": page.url,
        "screenshot": shot,
    }


async def _checkin(page: Page, settings: Settings) -> dict[str, Any]:
    if await _text_visible(page, "p", CHECKED_TEXT):
        return {
            "status": "already_checked_in",
            "checked_in": True,
            "message": "今天已经签到过了。",
            "url": page.url,
        }

    button = page.locator("button", has_text=CHECKIN_BUTTON_TEXT).first
    try:
        await button.wait_for(state="visible", timeout=10_000)
    except PlaywrightTimeoutError:
        if await _text_visible(page, "p", CHECKED_TEXT):
            return {
                "status": "already_checked_in",
                "checked_in": True,
                "message": "今天已经签到过了。",
                "url": page.url,
            }
        shot = await _screenshot(page, "checkin_button_not_found.png")
        return {
            "status": "failed",
            "checked_in": False,
            "message": "未找到签到按钮，页面结构可能已变化。",
            "url": page.url,
            "screenshot": shot,
        }

    await button.click()
    await page.wait_for_timeout(2_500)

    early = await _wait_for_captcha_or_result(page, settings)
    if early is not None:
        return early

    result = await _handle_captcha(page, settings)
    return result


async def _launch(playwright: Any, settings: Settings) -> Browser:
    options: dict[str, Any] = {
        "headless": settings.headless,
        "args": [
            "--window-size=1280,800",
            "--disable-blink-features=AutomationControlled",
            "--lang=zh-CN",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-dev-shm-usage",
        ],
    }
    chrome_path = _resolve_chrome_path(settings.chrome_binary_path)
    if chrome_path:
        options["executable_path"] = chrome_path
    return await playwright.chromium.launch(**options)


async def run_checkin(settings: Settings) -> dict[str, Any]:
    """Run the full login + check-in flow and return a structured result."""
    async with async_playwright() as playwright:
        browser: Browser | None = None
        try:
            browser = await _launch(playwright, settings)
            context = await browser.new_context(
                viewport={"width": 1280, "height": 800},
                locale="zh-CN",
                user_agent=USER_AGENT,
            )
            await context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
            )
            page = await context.new_page()
            page.set_default_timeout(settings.timeout_ms)

            login_error = await _login(page, settings)
            if login_error is not None:
                return login_error

            await _dismiss_age_gate(page)
            return await _checkin(page, settings)

        except PlaywrightTimeoutError as exc:
            return {
                "status": "timeout",
                "checked_in": False,
                "message": f"Playwright 操作超时: {exc}",
            }
        except PlaywrightError as exc:
            return {
                "status": "error",
                "checked_in": False,
                "message": f"Playwright 执行失败: {exc}",
            }
        except Exception as exc:
            return {
                "status": "error",
                "checked_in": False,
                "message": f"签到流程异常: {exc}",
            }
        finally:
            if browser is not None:
                try:
                    await browser.close()
                except Exception:
                    pass
