"""Where the API hands over jobs: to Celery, or to threads of its own process (KONVERT_LOCAL)."""

from __future__ import annotations

from core.config import get_settings
from worker import local
from worker.celery_app import app
from worker.tasks import run_job


def start(job_id: str) -> str:
    """Returns the id that `cancel` needs."""
    if get_settings().local:
        local.start(job_id)
        return job_id
    return str(run_job.delay(job_id).id)


def cancel(job_id: str, task_id: str) -> None:
    if get_settings().local:
        local.cancel(job_id)
    else:
        app.control.revoke(task_id, terminate=True)
