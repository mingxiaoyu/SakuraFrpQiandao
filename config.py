"""Runtime settings loaded from tool arguments and environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass

DEFAULT_LOGIN_URL = "https://www.natfrp.com/user/"
DEFAULT_CAPTCHA_TIMEOUT = 120
DEFAULT_TIMEOUT_MS = 20_000


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    username: str
    password: str
    headless: bool
    captcha_timeout: int
    timeout_ms: int
    login_url: str
    chrome_binary_path: str | None

    @classmethod
    def from_sources(
        cls,
        *,
        username: str = "",
        password: str = "",
        headless: bool | None = None,
        captcha_timeout: int | None = None,
    ) -> "Settings":
        resolved_username = (username or os.environ.get("SAKURAFRP_USER", "")).strip()
        resolved_password = password or os.environ.get("SAKURAFRP_PASS", "")
        if not resolved_username or not resolved_password:
            raise ValueError(
                "SakuraFrp credentials missing: pass username/password or set "
                "SAKURAFRP_USER and SAKURAFRP_PASS."
            )

        return cls(
            username=resolved_username,
            password=resolved_password,
            headless=(_env_bool("SAKURAFRP_HEADLESS", False) if headless is None else headless),
            captcha_timeout=max(
                0,
                (
                    _env_int("SAKURAFRP_CAPTCHA_TIMEOUT", DEFAULT_CAPTCHA_TIMEOUT)
                    if captcha_timeout is None
                    else captcha_timeout
                ),
            ),
            timeout_ms=max(1_000, _env_int("SAKURAFRP_TIMEOUT_MS", DEFAULT_TIMEOUT_MS)),
            login_url=os.environ.get("SAKURAFRP_LOGIN_URL", DEFAULT_LOGIN_URL).strip()
            or DEFAULT_LOGIN_URL,
            chrome_binary_path=os.environ.get("CHROME_BINARY_PATH", "").strip() or None,
        )
