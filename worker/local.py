"""The worker without Celery and Redis: threads of the API process, for one computer (apps/local.py).

Every job still runs in a process of its own (core/isolation.py); a thread only waits for it."""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import select

from core import isolation
from core.cleanup import cleanup_expired
from core.config import get_settings
from core.db import ACTIVE_STATES, Job, session_scope
from core.errors import OperationFailed
from worker.tasks import process

log = logging.getLogger("konvert.local")
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="job")


def start(job_id: str) -> None:
    _pool.submit(_run, job_id)


def cancel(job_id: str) -> None:
    """Returns when the job is over, so that its files can be deleted (Windows keeps open ones)."""
    isolation.stop(job_id, OperationFailed("Cancelled."))


def _run(job_id: str) -> None:
    limit = threading.Timer(
        get_settings().job_time_limit, isolation.stop, (job_id, SoftTimeLimitExceeded())
    )
    limit.daemon = True
    limit.start()
    try:
        # Not through the Celery task: it is set up at its first call, and two first calls at the same
        # time get in each other's way.
        process(job_id)
    except Exception:
        log.exception("job %s could not be run", job_id)
        _fail(job_id)  # or it would wait for ever
    finally:
        limit.cancel()


def _fail(job_id: str) -> None:
    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is not None and job.status in ACTIVE_STATES:
            job.status = "failed"
            job.error = "Processing failed. Please try another file or settings."


def give_up_old_jobs() -> int:
    """Jobs that were running when the program was closed will never finish."""
    with session_scope() as db:
        old = db.scalars(select(Job).where(Job.status.in_(ACTIVE_STATES))).all()
        for job in old:
            job.status = "failed"
            job.error = "KONVERT was closed before this was finished. Please run it again."
        return len(old)


def keep_clean() -> None:
    """Delete expired files now and then again and again, like Celery's beat."""

    def work() -> None:
        while True:
            try:
                cleanup_expired()
            except Exception:
                log.exception("cleanup failed")
            time.sleep(get_settings().cleanup_interval_seconds)

    threading.Thread(target=work, name="cleanup", daemon=True).start()
