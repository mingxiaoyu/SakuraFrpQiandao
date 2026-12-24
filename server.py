"""MCP server for SakuraFrp daily check-in using Playwright only."""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from config import Settings
from playwright_checkin import run_checkin

mcp = FastMCP("sakurafrp-checkin")


@mcp.tool()
async def sakurafrp_checkin(
    username: str = "",
    password: str = "",
    headless: bool | None = None,
    captcha_timeout: int | None = None,
) -> dict[str, Any]:
    """Log in to SakuraFrp with Playwright and perform the daily check-in.

    Credentials can be passed as arguments or supplied through the
    SAKURAFRP_USER / SAKURAFRP_PASS environment variables.

    When a GeeTest captcha appears, the browser stays open until it is solved
    manually (requires headless=False) or captcha_timeout seconds elapse.
    """
    settings = Settings.from_sources(
        username=username,
        password=password,
        headless=headless,
        captcha_timeout=captcha_timeout,
    )
    return await run_checkin(settings)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
