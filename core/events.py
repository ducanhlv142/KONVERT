"""Job events: the worker publishes them, the API relays them to browsers as SSE.

They travel over Redis pub/sub, or straight through memory when everything runs in one process."""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

import redis
import redis.asyncio as aioredis

from core.config import get_settings

# Waits so many seconds for the next event (JSON), None = nothing came.
Following = Callable[[float], Awaitable[str | None]]

_listeners: dict[str, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[str]]]] = {}
_lock = threading.Lock()


def channel(job_id: str) -> str:
    return f"konvert:job:{job_id}"


def publish_job_event(job_id: str, payload: dict[str, Any]) -> None:
    """Best-effort publish; a Redis hiccup must never fail a job."""
    message = json.dumps(payload)
    if get_settings().local:
        with _lock:
            for loop, queue in _listeners.get(job_id, []):
                loop.call_soon_threadsafe(queue.put_nowait, message)
        return
    try:
        client = redis.Redis.from_url(get_settings().redis_url, socket_timeout=2)
        client.publish(channel(job_id), message)
    except redis.RedisError:
        pass


@asynccontextmanager
async def follow_job(job_id: str) -> AsyncIterator[Following]:
    """Events that are published from now on."""
    if get_settings().local:
        queue: asyncio.Queue[str] = asyncio.Queue()
        listener = (asyncio.get_running_loop(), queue)

        async def from_memory(seconds: float) -> str | None:
            try:
                return await asyncio.wait_for(queue.get(), seconds)
            except TimeoutError:
                return None

        with _lock:
            _listeners.setdefault(job_id, []).append(listener)
        try:
            yield from_memory
        finally:
            with _lock:
                _listeners[job_id].remove(listener)
                if not _listeners[job_id]:
                    del _listeners[job_id]
        return

    client = aioredis.from_url(get_settings().redis_url)
    pubsub = client.pubsub()

    async def from_redis(seconds: float) -> str | None:
        message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=seconds)
        return None if message is None else str(message["data"].decode())

    try:
        await pubsub.subscribe(channel(job_id))
        yield from_redis
    finally:
        await pubsub.aclose()
        await client.aclose()
