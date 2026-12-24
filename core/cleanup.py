"""TTL cleanup shared by the Celery beat task and tests."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select

from core.accounts import remove_expired_sessions
from core.config import get_settings
from core.db import ACTIVE_STATES, Job, session_scope, utcnow
from core.storage import LocalStorage


def cleanup_expired(storage: LocalStorage | None = None) -> list[str]:
    """Delete expired files/outputs. Never touches anything an active job still needs."""
    settings = get_settings()
    storage = storage or LocalStorage(settings.data_dir)
    removed: list[str] = []
    with session_scope() as db:
        now = utcnow()
        active = []
        for job in db.scalars(select(Job).where(Job.status.in_(ACTIVE_STATES))).all():
            if _expired(job, now):  # stuck or lost: stop protecting it
                job.status, job.error = "failed", "The job expired before it finished."
            else:
                active.append(job)
        protected: set[str] = {j.id for j in active}
        for job in active:
            protected.update(job.input_file_ids)

        for job in db.scalars(select(Job).where(Job.expires_at < now)).all():
            if job.id in protected:
                continue
            storage.delete("jobs", job.id)
            if job.status not in ("expired", "cancelled", "failed"):
                job.status = "expired"
            job.outputs = []
            removed.append(f"jobs/{job.id}")

    remove_expired_sessions()
    removed += storage.purge_expired(settings.ttl_seconds, protected)
    return removed


def _expired(job: Job, now: datetime) -> bool:
    expires = job.expires_at if job.expires_at.tzinfo else job.expires_at.replace(tzinfo=UTC)
    return expires < now
