"""Job events over Redis pub/sub (worker publishes, API relays to browsers as SSE)."""

from __future__ import annotations

import json
from typing import Any

import redis

from core.config import get_settings


def channel(job_id: str) -> str:
    return f"konvert:job:{job_id}"


def publish_job_event(job_id: str, payload: dict[str, Any]) -> None:
    """Best-effort publish; a Redis hiccup must never fail a job."""
    try:
        client = redis.Redis.from_url(get_settings().redis_url, socket_timeout=2)
        client.publish(channel(job_id), json.dumps(payload))
    except redis.RedisError:
        pass
