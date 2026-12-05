"""Celery application: job execution plus the periodic TTL cleanup."""

from __future__ import annotations

from celery import Celery

from core.config import get_settings

settings = get_settings()

app = Celery("konvert", broker=settings.redis_url, backend=None, include=["worker.tasks"])
app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    task_ignore_result=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_soft_time_limit=settings.job_time_limit,
    task_time_limit=settings.job_time_limit + 30,
    broker_connection_retry_on_startup=True,
    worker_max_tasks_per_child=50,
    beat_schedule={
        "cleanup-expired": {
            "task": "worker.tasks.cleanup_expired_task",
            "schedule": float(settings.cleanup_interval_seconds),
        }
    },
)
