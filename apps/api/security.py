"""Cross-cutting security: anonymous owner cookie, rate limiting, response headers."""

from __future__ import annotations

import secrets
import time
from collections.abc import Awaitable, Callable

import redis.asyncio as aioredis
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from core.config import get_settings

COOKIE = "konvert_sid"


def get_owner(request: Request, response: Response) -> str:
    """Anonymous per-browser id. Binds uploads/jobs to the browser that created them."""
    sid = request.cookies.get(COOKIE, "")
    if len(sid) < 22 or len(sid) > 64:
        sid = secrets.token_urlsafe(24)
        response.set_cookie(
            COOKIE,
            sid,
            httponly=True,
            samesite="lax",
            secure=get_settings().cookie_secure,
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
    """Fixed-window per-IP limiter on Redis. Fails open if Redis is unreachable."""

    def __init__(self, app: object) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self._redis: aioredis.Redis | None = None

    def _client(self) -> aioredis.Redis:
        if self._redis is None:
            self._redis = aioredis.from_url(get_settings().redis_url, socket_timeout=1)
        return self._redis

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.url.path == "/api/health":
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
        if count > limit:
            return JSONResponse(
                {"detail": "Too many requests. Please slow down."},
                status_code=429,
                headers={"Retry-After": "30"},
            )
        return await call_next(request)
