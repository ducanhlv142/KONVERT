"""Cross-cutting security: who owns a request, rate limiting, response headers."""

from __future__ import annotations

import re
import secrets
import time
from collections.abc import Awaitable, Callable

import redis.asyncio as aioredis
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from core import accounts
from core.config import get_settings
from core.db import User
from core.errors import KonvertError

COOKIE = "konvert_sid"
SESSION_COOKIE = "konvert_session"
_ANONYMOUS_ID = re.compile(r"[A-Za-z0-9_-]{22,64}")


class SignInRequired(KonvertError):
    status_code = 401


def secure_cookies() -> bool:
    settings = get_settings()
    return settings.cookie_secure or settings.public_url.lower().startswith("https://")


def current_user(request: Request) -> User | None:
    if not get_settings().login_available:
        return None
    return accounts.user_for(request.cookies.get(SESSION_COOKIE, ""))


def get_owner(request: Request, response: Response) -> str:
    """Who uploads and jobs belong to: the signed-in user, or else this browser (a random id)."""
    user = current_user(request)
    if user is not None:
        return accounts.OWNER_PREFIX + user.id
    if get_settings().login_available and get_settings().login_required:
        raise SignInRequired("Please sign in with Google.")
    sid = request.cookies.get(COOKIE, "")
    if not _ANONYMOUS_ID.fullmatch(sid):  # also keeps anyone from posing as a user's owner id
        sid = secrets.token_urlsafe(24)
        # Whoever only reads owns nothing yet. Were an id handed out here too, a page that loads
        # its history while the first upload starts would get two, and lose one of them.
        if request.method not in ("GET", "HEAD"):
            response.set_cookie(
                COOKIE,
                sid,
                httponly=True,
                samesite="lax",
                secure=secure_cookies(),
                max_age=60 * 60 * 24 * 30,
            )
    return sid


class SecurityHeaders(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "DENY")
        # The API returns JSON and downloads only: nothing in a response may load or run anything.
        response.headers.setdefault(
            "Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"
        )
        response.headers.setdefault("Cache-Control", "no-store")  # routes may override
        return response


class RateLimit(BaseHTTPMiddleware):
    """Fixed-window per-IP limiter on Redis. Fails open if Redis is unreachable, and then leaves it
    alone for a few seconds so that not every request waits for the connection to fail."""

    def __init__(self, app: object) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self._redis: aioredis.Redis | None = None
        self._skip_until = 0.0

    def _client(self) -> aioredis.Redis:
        if self._redis is None:
            self._redis = aioredis.from_url(get_settings().redis_url, socket_timeout=1)
        return self._redis

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.url.path == "/api/health" or time.monotonic() < self._skip_until:
            return await call_next(request)
        if get_settings().local:  # one person on their own computer
            return await call_next(request)
        limit = get_settings().rate_limit_per_minute
        ip = request.client.host if request.client else "unknown"
        key = f"konvert:rl:{ip}:{int(time.time() // 60)}"
        try:
            client = self._client()
            count = await client.incr(key)
            if count == 1:
                await client.expire(key, 90)
        except Exception:
            count = 0  # fail open
            self._skip_until = time.monotonic() + 5
        if count > limit:
            return JSONResponse(
                {"detail": "Too many requests. Please slow down."},
                status_code=429,
                headers={"Retry-After": "30"},
            )
        return await call_next(request)
