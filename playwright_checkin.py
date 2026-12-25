"""Playwright-driven SakuraFrp check-in flow with agent-solved captcha support."""

from __future__ import annotations

import secrets
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from playwright.async_api import (
    Browser,
    Error as PlaywrightError,
    Locator,
    Page,
    TimeoutError as PlaywrightTimeoutError,
    async_playwright,
)

from config import Settings

CHECKIN_BUTTON_TEXT = "点击这里签到"
CHECKED_TEXT = "今天已经签到过啦"
CAPTCHA_SELECTOR = ".geetest_tip_img, .geetest_panel, .geetest_item"
CAPTCHA_ITEM_SELECTOR = ".geetest_item"
CAPTCHA_PANEL_SELECTORS = (
    ".geetest_box",
    ".geetest_window",
    ".geetest_panel",
    ".geetest_popup",
    ".geetest_widget",
)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)

_LABEL_SCRIPT = """
(boxes) => {
  const old = document.getElementById("sakurafrp-mcp-captcha-labels");
  if (old) old.remove();
  if (!boxes.length) return;
  const root = document.createElement("div");
  root.id = "sakurafrp-mcp-captcha-labels";
  root.style.cssText = [
    "position:fixed",
    "left:0",
    "top:0",
    "width:100vw",
    "height:100vh",
    "pointer-events:none",
    "z-index:2147483647",
  ].join(";");
  for (const item of boxes) {
    const badge = document.createElement("div");
    badge.textContent = String(item.position);
    badge.style.cssText = [
      "position:absolute",
      `left:${Math.max(0, item.x + 3)}px`,
      `top:${Math.max(0, item.y + 3)}px`,
      "min-width:26px",
      "height:26px",
      "padding:0 4px",
      "box-sizing:border-box",
      "border-radius:6px",
      "background:#dc2626",
      "color:#ffffff",
      "font:700 16px/26px Arial,sans-serif",
      "text-align:center",
      "box-shadow:0 0 0 2px #ffffff",
    ].join(";");
    root.appendChild(badge);
  }
  document.documentElement.appendChild(root);
}
"""

_LABEL_REMOVE_SCRIPT = """
() => document.getElementById("sakurafrp-mcp-captcha-labels")?.remove()
"""


@dataclass
class CaptchaImage:
    name: str
    mime_type: str
    data: bytes


@dataclass
class CheckinOutcome:
    payload: dict[str, Any]
    images: list[CaptchaImage] = field(default_factory=list)


@dataclass
class PendingSession:
    playwright: Any
    browser: Browser
    page: Page
    settings: Settings
    expires_at: float
    clickable_count: int = 0


_sessions: dict[str, PendingSession] = {}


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


async def _visible_page_text(page: Page) -> str:
    try:
        return await page.locator("body").inner_text(timeout=2_000)
    except PlaywrightError:
        return ""


async def _is_checked_in(page: Page) -> bool:
    # The success hint is not guaranteed to stay inside a <p> element; match
    # it against all rendered page text instead of a specific tag.
    compact = "".join((await _visible_page_text(page)).split())
    return CHECKED_TEXT in compact


async def _page_text_excerpt(page: Page, limit: int = 500) -> str | None:
    text = " ".join((await _visible_page_text(page)).split())
    return text[:limit] or None


def _outcome_from_payload(
    payload: dict[str, Any],
    images: list[CaptchaImage] | None = None,
) -> CheckinOutcome:
    result_images = list(images or [])
    screenshot = payload.get("screenshot")
    if not result_images and isinstance(screenshot, str) and screenshot:
        try:
            data = Path(screenshot).read_bytes()
        except OSError:
            pass
        else:
            result_images.append(
                CaptchaImage(
                    name=Path(screenshot).name,
                    mime_type="image/png",
                    data=data,
                )
            )
    return CheckinOutcome(payload=payload, images=result_images)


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


def _success_payload(page: Page) -> dict[str, Any]:
    return {
        "status": "success",
        "checked_in": True,
        "message": "签到成功。",
        "url": page.url,
    }


async def _final_status(page: Page, settings: Settings) -> dict[str, Any]:
    if await _is_checked_in(page):
        return _success_payload(page)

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
        if await _is_checked_in(page):
            return _success_payload(page)
        shot = await _screenshot(page, "checkin_unknown.png")
        return {
            "status": "unknown",
            "checked_in": None,
            "message": "无法确认签到结果：未找到签到按钮，也未匹配到已签到提示，请读取页面截图或文本确认。",
            "url": page.url,
            "screenshot": shot,
            "page_text": await _page_text_excerpt(page),
        }


async def _wait_for_captcha_or_result(
    page: Page, settings: Settings
) -> dict[str, Any] | None:
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if await _is_checked_in(page):
            return _success_payload(page)
        if await _is_visible(page, CAPTCHA_SELECTOR):
            return None
        await page.wait_for_timeout(500)
    return None


async def _check_captcha(page: Page, settings: Settings) -> dict[str, Any] | str:
    if not await _is_visible(page, CAPTCHA_SELECTOR):
        await page.reload(wait_until="domcontentloaded")
        await page.wait_for_timeout(2_000)
        return await _final_status(page, settings)
    return "captcha_pending"


async def _find_captcha_panel(page: Page) -> Locator | None:
    for selector in CAPTCHA_PANEL_SELECTORS:
        try:
            locator = page.locator(selector).first
            if await locator.is_visible():
                return locator
        except PlaywrightError:
            continue
    return None


async def _capture_captcha(
    page: Page,
) -> tuple[dict[str, Any], list[CaptchaImage], int]:
    panel = await _find_captcha_panel(page)
    if panel is not None:
        try:
            await panel.scroll_into_view_if_needed(timeout=1_500)
        except PlaywrightError:
            pass

    items = page.locator(CAPTCHA_ITEM_SELECTOR)
    try:
        item_count = await items.count()
    except PlaywrightError:
        item_count = 0

    # SakuraFrp's GeeTest 九宫格 renders 10 .geetest_item elements: the first
    # nine are selectable cells and the last one is the reference icon.
    clickable_count = 9 if item_count >= 10 else item_count

    boxes: list[dict[str, float | int]] = []
    for index in range(clickable_count):
        try:
            locator = items.nth(index)
            if not await locator.is_visible():
                continue
            box = await locator.bounding_box()
        except PlaywrightError:
            continue
        if not box:
            continue
        boxes.append(
            {
                "position": index + 1,
                "x": round(box["x"], 1),
                "y": round(box["y"], 1),
                "width": round(box["width"], 1),
                "height": round(box["height"], 1),
            }
        )

    images: list[CaptchaImage] = []
    try:
        await page.evaluate(_LABEL_SCRIPT, boxes)
        data: bytes | None = None
        if panel is not None:
            try:
                data = await panel.screenshot(type="png")
            except PlaywrightError:
                data = None
        if not data:
            try:
                data = await page.screenshot(type="png", full_page=False)
            except PlaywrightError:
                data = None
        if data:
            images.append(CaptchaImage(name="captcha.png", mime_type="image/png", data=data))
    finally:
        try:
            await page.evaluate(_LABEL_REMOVE_SCRIPT)
        except PlaywrightError:
            pass

    instructions = (
        "读取附带的验证码截图。截图上红色数字标出了可点击的候选格子；"
        "找出与题目目标/参考图相同的候选格子，调用 sakurafrp_submit_captcha "
        "提交这些编号（1-based 数组，可多个）。"
    )
    if item_count >= 10:
        instructions += " 第 10 个 .geetest_item 是参考图，未标注且不要点击。"

    captcha = {
        "type": "geetest_grid",
        "image_names": [image.name for image in images],
        "clickable_positions": list(range(1, clickable_count + 1)),
        "items": boxes,
        "instructions": instructions,
    }
    return captcha, images, clickable_count


async def _make_challenge(
    page: Page,
    session_id: str,
    settings: Settings,
    *,
    status: str = "captcha_required",
    message: str | None = None,
) -> tuple[CheckinOutcome, int]:
    captcha, images, clickable_count = await _capture_captcha(page)
    payload = {
        "status": status,
        "checked_in": False,
        "message": message
        or (
            "出现 GeeTest 验证码。请读取附带验证码截图中的红色编号，"
            f"然后调用 sakurafrp_submit_captcha(session_id={session_id!r}, positions=[...])。"
        ),
        "url": page.url,
        "session_id": session_id,
        "expires_in": max(1, int(settings.captcha_timeout)),
        "captcha": captcha,
    }
    return CheckinOutcome(payload=payload, images=images), clickable_count


async def _close_resources(browser: Browser | None, playwright: Any | None) -> None:
    if browser is not None:
        try:
            await browser.close()
        except Exception:
            pass
    if playwright is not None:
        try:
            await playwright.stop()
        except Exception:
            pass


async def _open_page(playwright: Any, settings: Settings) -> tuple[Browser, Page]:
    browser = await _launch(playwright, settings)
    try:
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
        return browser, page
    except Exception:
        try:
            await browser.close()
        except Exception:
            pass
        raise


async def _checkin(page: Page, settings: Settings) -> dict[str, Any] | str:
    if await _is_checked_in(page):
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
        if await _is_checked_in(page):
            return {
                "status": "already_checked_in",
                "checked_in": True,
                "message": "今天已经签到过了。",
                "url": page.url,
            }
        shot = await _screenshot(page, "checkin_button_not_found.png")
        return {
            "status": "unknown",
            "checked_in": None,
            "message": "未找到签到按钮，也未匹配到已签到提示；页面结构可能已变化或今日已签到，请读取页面截图或文本确认。",
            "url": page.url,
            "screenshot": shot,
            "page_text": await _page_text_excerpt(page),
        }

    await button.click()
    await page.wait_for_timeout(2_500)

    early = await _wait_for_captcha_or_result(page, settings)
    if early is not None:
        return early

    return await _check_captcha(page, settings)


async def _launch(playwright: Any, settings: Settings) -> Browser:
    return await playwright.chromium.launch(
        headless=settings.headless,
        args=[
            "--window-size=1280,800",
            "--disable-blink-features=AutomationControlled",
            "--lang=zh-CN",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-dev-shm-usage",
        ],
    )


async def _drop_session(session_id: str) -> None:
    session = _sessions.pop(session_id, None)
    if session is not None:
        await _close_resources(session.browser, session.playwright)


async def _cleanup_expired() -> None:
    now = time.monotonic()
    expired = [
        session_id
        for session_id, session in _sessions.items()
        if now >= session.expires_at
    ]
    for session_id in expired:
        await _drop_session(session_id)


async def _click_confirm(page: Page) -> None:
    try:
        confirm_button = page.locator(".geetest_commit")
        await confirm_button.wait_for(state="attached", timeout=5_000)
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            classes = await confirm_button.get_attribute("class") or ""
            if "geetest_disable" not in classes:
                break
            await page.wait_for_timeout(200)
        await confirm_button.click(force=True)
    except PlaywrightTimeoutError:
        # Some captcha variants auto-submit after selecting the cells.
        pass


async def run_checkin(settings: Settings) -> CheckinOutcome:
    """Start login + check-in. If a captcha appears, keep the browser alive."""
    await _cleanup_expired()

    playwright = None
    browser: Browser | None = None
    keep_open = False
    try:
        playwright = await async_playwright().start()
        browser, page = await _open_page(playwright, settings)

        login_error = await _login(page, settings)
        if login_error is not None:
            return _outcome_from_payload(login_error)

        await _dismiss_age_gate(page)
        result = await _checkin(page, settings)

        if not isinstance(result, str):
            return _outcome_from_payload(result)

        if settings.captcha_timeout <= 0:
            captcha, images, _ = await _capture_captcha(page)
            shot = await _screenshot(page, "captcha_required.png")
            return _outcome_from_payload(
                {
                    "status": "captcha_required",
                    "checked_in": False,
                    "message": "出现 GeeTest 验证码，但 captcha_timeout=0，未创建可提交的验证码会话。",
                    "url": page.url,
                    "screenshot": shot,
                    "captcha": captcha,
                },
                images,
            )

        session_id = secrets.token_urlsafe(12)
        outcome, clickable_count = await _make_challenge(page, session_id, settings)
        _sessions[session_id] = PendingSession(
            playwright=playwright,
            browser=browser,
            page=page,
            settings=settings,
            expires_at=time.monotonic() + max(settings.captcha_timeout, 1),
            clickable_count=clickable_count,
        )
        keep_open = True
        return outcome

    except PlaywrightTimeoutError as exc:
        return CheckinOutcome(
            payload={
                "status": "timeout",
                "checked_in": False,
                "message": f"Playwright 操作超时: {exc}",
            }
        )
    except PlaywrightError as exc:
        return CheckinOutcome(
            payload={
                "status": "error",
                "checked_in": False,
                "message": f"Playwright 执行失败: {exc}",
            }
        )
    except Exception as exc:
        return CheckinOutcome(
            payload={
                "status": "error",
                "checked_in": False,
                "message": f"签到流程异常: {exc}",
            }
        )
    finally:
        if not keep_open:
            await _close_resources(browser, playwright)


async def submit_captcha(session_id: str, positions: list[int]) -> CheckinOutcome:
    """Submit visual captcha positions for a pending check-in session."""
    await _cleanup_expired()

    session = _sessions.get(session_id)
    if session is None or time.monotonic() >= session.expires_at:
        if session is not None:
            await _drop_session(session_id)
        return CheckinOutcome(
            payload={
                "status": "session_expired",
                "checked_in": False,
                "message": "验证码会话不存在或已超时，请重新调用 sakurafrp_checkin。",
            }
        )

    cleaned: list[int] = []
    for position in positions:
        if position not in cleaned:
            cleaned.append(position)

    if not cleaned:
        return CheckinOutcome(
            payload={
                "status": "invalid_arguments",
                "checked_in": False,
                "message": "positions 不能为空，请阅读验证码截图后提交要点击的编号。",
                "session_id": session_id,
            }
        )

    if any(position < 1 or position > session.clickable_count for position in cleaned):
        return CheckinOutcome(
            payload={
                "status": "invalid_arguments",
                "checked_in": False,
                "message": (
                    f"positions 超出范围，可用编号为 1..{session.clickable_count}。"
                ),
                "session_id": session_id,
            }
        )

    page = session.page
    try:
        items = page.locator(CAPTCHA_ITEM_SELECTOR)
        for position in cleaned:
            await items.nth(position - 1).click()
            await page.wait_for_timeout(350)

        await _click_confirm(page)

        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            if await _is_checked_in(page):
                await _drop_session(session_id)
                return CheckinOutcome(payload=_success_payload(page))
            if not await _is_visible(page, CAPTCHA_SELECTOR):
                break
            await page.wait_for_timeout(500)

        if await _is_visible(page, CAPTCHA_SELECTOR):
            session.expires_at = time.monotonic() + max(session.settings.captcha_timeout, 1)
            outcome, clickable_count = await _make_challenge(
                page,
                session_id,
                session.settings,
                status="captcha_retry",
                message=(
                    "验证码可能未通过。请重新读取附带截图中的红色编号，"
                    "并再次调用 sakurafrp_submit_captcha。"
                ),
            )
            session.clickable_count = clickable_count
            return outcome

        await page.wait_for_timeout(2_000)
        if await _is_checked_in(page):
            await _drop_session(session_id)
            return CheckinOutcome(payload=_success_payload(page))

        await page.reload(wait_until="domcontentloaded")
        await page.wait_for_timeout(2_000)
        final = await _final_status(page, session.settings)
        await _drop_session(session_id)
        return _outcome_from_payload(final)

    except PlaywrightTimeoutError as exc:
        await _drop_session(session_id)
        return CheckinOutcome(
            payload={
                "status": "timeout",
                "checked_in": False,
                "message": f"Playwright 操作超时: {exc}",
            }
        )
    except PlaywrightError as exc:
        await _drop_session(session_id)
        return CheckinOutcome(
            payload={
                "status": "error",
                "checked_in": False,
                "message": f"Playwright 执行失败: {exc}",
            }
        )
    except Exception as exc:
        await _drop_session(session_id)
        return CheckinOutcome(
            payload={
                "status": "error",
                "checked_in": False,
                "message": f"验证码提交流程异常: {exc}",
            }
        )


async def cancel_checkin(session_id: str) -> CheckinOutcome:
    """Close a pending captcha browser session."""
    existed = session_id in _sessions
    await _drop_session(session_id)
    return CheckinOutcome(
        payload={
            "status": "cancelled" if existed else "session_not_found",
            "checked_in": False,
            "message": "已关闭验证码会话。" if existed else "验证码会话不存在。",
            "session_id": session_id,
        }
    )


async def close_all_sessions() -> None:
    """Close every pending captcha browser session."""
    for session_id in list(_sessions):
        await _drop_session(session_id)
