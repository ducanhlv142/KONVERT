"""Celery tasks. Logs carry metadata only (ids, operation, status), never file content."""

from __future__ import annotations

import logging
import shutil
import time
from pathlib import Path

from celery.exceptions import SoftTimeLimitExceeded

from core.cleanup import cleanup_expired
from core.config import get_settings
from core.db import Job, scrub_secrets, session_scope, utcnow
from core.errors import KonvertError
from core.events import publish_job_event
from core.isolation import JobCrashed
from core.isolation import run as run_isolated
from core.registry import JobContext, get_registry, load_plugins
from core.storage import LocalStorage
from worker.celery_app import app

log = logging.getLogger("konvert.worker")


def _update(job_id: str, **fields: object) -> dict[str, object] | None:
    """Persist job changes and publish them. Returns the public view, or None if the job is gone."""
    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is None or job.status == "cancelled":
            return None
        for key, value in fields.items():
            setattr(job, key, value)
        job.updated_at = utcnow()
        public = job.to_public()
    publish_job_event(job_id, public)
    return public


def process(job_id: str) -> None:
    """Runs one job and stores how it ended. Knows nothing of Celery (see worker/local.py)."""
    settings = get_settings()
    storage = LocalStorage(settings.data_dir)

    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is None or job.status != "queued":
            return
        op_id, raw_params, file_ids = job.operation_id, dict(job.params), list(job.input_file_ids)
    if _update(job_id, status="running", progress=0.0, message="Starting") is None:
        return
    log.info("job %s started op=%s", job_id, op_id)

    out_dir = storage.job_dir(job_id)
    work_dir = out_dir / ".work"
    last_emit = 0.0

    def report(fraction: float, message: str) -> None:
        nonlocal last_emit
        now = time.monotonic()
        if fraction < 1.0 and now - last_emit < 0.2:
            return
        last_emit = now
        _update(job_id, progress=fraction, message=message[:200])

    try:
        registry = load_plugins()
        inputs: list[Path] = []
        for fid in file_ids:
            fdir = storage.file_dir(fid)
            meta = storage.read_json(fdir / "meta.json")
            inputs.append(fdir / str(meta["stored_name"]))
        ctx = JobContext(job_id=job_id, work_dir=work_dir, output_dir=out_dir, report=report)
        outputs, fidelity = run_isolated(registry, op_id, inputs, raw_params, ctx)
        done = _update(
            job_id,
            status="succeeded",
            progress=1.0,
            message="Done",
            outputs=[p.name for p in outputs],
            fidelity=fidelity.model_dump(),
        )
        if done is None:  # cancelled/deleted while running: leave nothing behind
            storage.delete("jobs", job_id)
        log.info("job %s finished", job_id)
    except SoftTimeLimitExceeded:
        _update(job_id, status="failed", error="Processing took too long and was stopped.")
        log.warning("job %s timed out", job_id)
    except KonvertError as exc:
        _update(job_id, status="failed", error=exc.user_message)
        log.info("job %s failed: %s", job_id, type(exc).__name__)
    except Exception as exc:
        reason = str(exc) if isinstance(exc, JobCrashed) else type(exc).__name__
        # Never leak internals to the UI; log only the exception type.
        _update(
            job_id, status="failed", error="Processing failed. Please try another file or settings."
        )
        log.error("job %s crashed: %s", job_id, reason)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
        op = get_registry().get(op_id)
        if op is not None:
            scrub_secrets(job_id, op.secret_params)


@app.task(name="worker.tasks.run_job")  # type: ignore[untyped-decorator]
def run_job(job_id: str) -> None:
    process(job_id)


@app.task(name="worker.tasks.cleanup_expired_task")  # type: ignore[untyped-decorator]
def cleanup_expired_task() -> int:
    removed = cleanup_expired()
    if removed:
        log.info("cleanup removed %d item(s)", len(removed))
    return len(removed)
