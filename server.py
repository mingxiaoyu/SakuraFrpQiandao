"""MCP server for SakuraFrp daily check-in using Playwright only."""

from __future__ import annotations

import base64
import json
import os
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp_types import CallToolResult, ImageContent, TextContent

from config import Settings
from playwright_checkin import (
    CheckinOutcome,
    cancel_checkin,
    close_all_sessions,
    run_checkin,
    submit_captcha,
)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


MCP_TRANSPORT = os.environ.get("MCP_TRANSPORT", "stdio").strip().lower()
MCP_HOST = os.environ.get("MCP_HOST", "127.0.0.1").strip() or "127.0.0.1"
MCP_PORT = int(os.environ.get("MCP_PORT", "8000"))
MCP_API_KEY = os.environ.get("MCP_API_KEY", "").strip()
MCP_STATELESS_HTTP = _env_bool("MCP_STATELESS_HTTP", False)


@asynccontextmanager
async def _lifespan(_: MCPServer[Any]) -> AsyncIterator[dict[str, Any]]:
    try:
        yield {}
    finally:
        await close_all_sessions()


mcp = MCPServer(
    "sakurafrp-checkin",
    version="0.2.0",
    lifespan=_lifespan,
)


def _to_call_tool_result(outcome: CheckinOutcome) -> CallToolResult:
    content: list[TextContent | ImageContent] = [
        TextContent(
            type="text",
            text=json.dumps(outcome.payload, ensure_ascii=False, indent=2),
        )
    ]
    for image in outcome.images:
        content.append(
            ImageContent(
                type="image",
                data=base64.b64encode(image.data).decode("ascii"),
                mime_type=image.mime_type,
            )
        )
    return CallToolResult(content=content, structured_content=outcome.payload)


class BearerAuthMiddleware:
    """Optional static bearer-token guard for HTTP transports."""

    def __init__(self, app: Any, api_key: str) -> None:
        self.app = app
        self.api_key = api_key

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        if scope.get("path") == "/healthz":
            body = json.dumps({"status": "ok"}).encode("utf-8")
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode("ascii")),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return

        headers = {key.lower(): value for key, value in scope.get("headers", [])}
        expected = f"Bearer {self.api_key}".encode("utf-8")
        if headers.get(b"authorization") != expected:
            body = json.dumps({"error": "unauthorized"}).encode("utf-8")
            await send(
                {
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode("ascii")),
                        (b"www-authenticate", b"Bearer"),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return

        await self.app(scope, receive, send)


@mcp.tool()
async def sakurafrp_checkin(
    username: str = "",
    password: str = "",
    headless: bool | None = None,
    captcha_timeout: int | None = None,
) -> CallToolResult:
    """Log in to SakuraFrp with Playwright and perform the daily check-in.

    Credentials can be passed as arguments or supplied through the
    SAKURAFRP_USER / SAKURAFRP_PASS environment variables.

    When a GeeTest captcha appears, this tool keeps the browser session alive
    and returns status "captcha_required" with a session_id and captcha image
    content. Read the captcha image yourself (the AI agent), then call
    sakurafrp_submit_captcha with the numbered positions matching the target.
    The captcha_timeout value controls how many seconds the pending browser
    session stays alive between captcha steps.
    """
    settings = Settings.from_sources(
        username=username,
        password=password,
        headless=headless,
        captcha_timeout=captcha_timeout,
    )
    return _to_call_tool_result(await run_checkin(settings))


@mcp.tool()
async def sakurafrp_submit_captcha(
    session_id: str,
    positions: list[int],
) -> CallToolResult:
    """Submit your visual answer to the current GeeTest captcha.

    Read the captcha image returned by sakurafrp_checkin (or a previous
    sakurafrp_submit_captcha retry). The red numbers on the screenshot are
    1-based positions. Pass every position whose icon matches the target or
    reference icon. If the captcha was not solved, a new captcha_retry image is
    returned for another attempt with the same session_id. Otherwise the final
    check-in result is returned and the browser session is closed.
    """
    return _to_call_tool_result(await submit_captcha(session_id, positions))


@mcp.tool()
async def sakurafrp_cancel_checkin(session_id: str) -> CallToolResult:
    """Close a pending captcha browser session without submitting it."""
    return _to_call_tool_result(await cancel_checkin(session_id))


def main() -> None:
    if MCP_TRANSPORT == "stdio":
        mcp.run(transport="stdio")
        return

    if MCP_TRANSPORT not in {"streamable-http", "sse"}:
        raise ValueError(
            "MCP_TRANSPORT must be one of: stdio, streamable-http, sse "
            f"(got {MCP_TRANSPORT!r})"
        )

    app = (
        mcp.streamable_http_app(
            host=MCP_HOST,
            stateless_http=MCP_STATELESS_HTTP,
        )
        if MCP_TRANSPORT == "streamable-http"
        else mcp.sse_app(host=MCP_HOST)
    )
    if MCP_API_KEY:
        app = BearerAuthMiddleware(app, MCP_API_KEY)

    uvicorn.run(app, host=MCP_HOST, port=MCP_PORT, log_level="info")


if __name__ == "__main__":
    main()
