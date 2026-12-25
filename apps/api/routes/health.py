from __future__ import annotations

import redis
from fastapi import APIRouter

from core.config import get_settings
from core.db import get_engine

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    """Liveness plus dependency checks (no sensitive details)."""
    status = {"api": "ok"}
    if not get_settings().local:
        try:
            redis.Redis.from_url(get_settings().redis_url, socket_timeout=1).ping()
            status["redis"] = "ok"
        except redis.RedisError:
            status["redis"] = "down"
    try:
        with get_engine().connect() as conn:
            conn.exec_driver_sql("SELECT 1")
        status["db"] = "ok"
    except Exception:
        status["db"] = "down"
    return status
