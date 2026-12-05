"""Create jobs, follow progress (SSE), download results."""

from __future__ import annotations

import asyncio
import json
import zipfile
from collections.abc import AsyncIterator
from typing import Any

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from kombu.exceptions import OperationalError
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.routes.files import load_owned_file
from apps.api.security import get_owner
from core.config import get_settings
from core.db import (
    ACTIVE_STATES,
    TERMINAL_STATES,
    Job,
    expiry_from_now,
    scrub_secrets,
    session_scope,
    utcnow,
)
from core.errors import ConflictError, KonvertError, NotFoundError, ValidationFailed
from core.events import channel
from core.pipeline import parse_params
from core.registry import accepts, get_registry
from core.storage import LocalStorage, get_storage, new_id
from worker.celery_app import app as celery_app
from worker.tasks import run_job

router = APIRouter(prefix="/jobs", tags=["jobs"])


class CreateJob(BaseModel):
    operation_id: str
    file_ids: list[str] = Field(min_length=1)
    params: dict[str, Any] = {}


class ServiceUnavailable(KonvertError):
    status_code = 503


def _get_owned(db: Session, job_id: str, owner: str) -> Job:
    job = db.get(Job, job_id)
    if job is None or job.owner != owner:
        raise NotFoundError("Job not found.")
    return job


@router.post("", status_code=201)
def create_job(
    body: CreateJob, owner: str = Depends(get_owner), storage: LocalStorage = Depends(get_storage)
) -> dict[str, Any]:
    settings = get_settings()
    op = get_registry().get(body.operation_id)
    if op is None:
        raise NotFoundError("Unknown operation.")
    if len(body.file_ids) > settings.max_files_per_job:
        raise ValidationFailed(f"Too many files (max {settings.max_files_per_job}).")
    n = len(body.file_ids)
    if n < op.min_inputs or (op.max_inputs is not None and n > op.max_inputs):
        need = f"{op.min_inputs}" if op.min_inputs == op.max_inputs else f"{op.min_inputs}+"
        raise ValidationFailed(f"This operation needs {need} file(s).")
    parse_params(op, body.params)  # fail fast, before queueing
    for fid in body.file_ids:
        info = load_owned_file(storage, fid, owner)
        if not accepts(op, info["mime"], info["extension"]):
            raise ValidationFailed(f"“{info['name']}” is not supported by this operation.")

    job_id = new_id()
    with session_scope() as db:
        job = Job(
            id=job_id,
            owner=owner,
            operation_id=op.id,
            params=body.params,
            input_file_ids=body.file_ids,
            status="queued",
            progress=0.0,
            message="",
            outputs=[],
            created_at=utcnow(),
            updated_at=utcnow(),
            expires_at=expiry_from_now(),
        )
        db.add(job)
        public = job.to_public()
    try:
        result = run_job.delay(job_id)
    except OperationalError as exc:
        with session_scope() as db:
            j = db.get(Job, job_id)
            if j:
                j.status, j.error = "failed", "The processing queue is unavailable."
        scrub_secrets(job_id, op.secret_params)
        raise ServiceUnavailable("The processing queue is unavailable. Try again shortly.") from exc
    with session_scope() as db:
        j = db.get(Job, job_id)
        if j:
            j.task_id = result.id
            public = j.to_public()
    return public


@router.get("")
def list_jobs(owner: str = Depends(get_owner)) -> list[dict[str, Any]]:
    """The caller's recent jobs (history)."""
    with session_scope() as db:
        rows = db.scalars(
            select(Job).where(Job.owner == owner).order_by(Job.created_at.desc()).limit(50)
        ).all()
        return [j.to_public() for j in rows]


@router.get("/{job_id}")
def get_job(job_id: str, owner: str = Depends(get_owner)) -> dict[str, Any]:
    with session_scope() as db:
        return _get_owned(db, job_id, owner).to_public()


@router.get("/{job_id}/events")
async def job_events(
    job_id: str, request: Request, owner: str = Depends(get_owner)
) -> StreamingResponse:
    """Server-Sent Events: a snapshot first, then live updates until the job ends."""
    with session_scope() as db:
        snapshot = _get_owned(db, job_id, owner).to_public()

    async def stream() -> AsyncIterator[str]:
        client = aioredis.from_url(get_settings().redis_url)
        pubsub = client.pubsub()
        try:
            await pubsub.subscribe(channel(job_id))
            # Re-read after subscribing so an update between snapshot and subscribe is not lost.
            with session_scope() as db:
                current = _get_owned(db, job_id, owner).to_public()
            yield f"data: {json.dumps(current)}\n\n"
            if current["status"] in TERMINAL_STATES:
                return
            idle = 0
            while not await request.is_disconnected():
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if msg is None:
                    idle += 1
                    if idle % 15 == 0:
                        yield ": keepalive\n\n"
                        # Safety net in case a pub/sub message was missed.
                        with session_scope() as db:
                            current = _get_owned(db, job_id, owner).to_public()
                        yield f"data: {json.dumps(current)}\n\n"
                        if current["status"] in TERMINAL_STATES:
                            return
                    continue
                idle = 0
                data = msg["data"].decode()
                yield f"data: {data}\n\n"
                if json.loads(data)["status"] in TERMINAL_STATES:
                    return
        except asyncio.CancelledError:
            raise
        finally:
            await pubsub.aclose()
            await client.aclose()

    _ = snapshot
    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/{job_id}/download")
def download(
    job_id: str,
    name: str | None = None,
    owner: str = Depends(get_owner),
    storage: LocalStorage = Depends(get_storage),
) -> FileResponse:
    """One output (by `name`), or the only output, or a ZIP of everything when there are several."""
    with session_scope() as db:
        job = _get_owned(db, job_id, owner)
        status, outputs = job.status, list(job.outputs)
    if status != "succeeded" or not outputs:
        raise ConflictError("The result is not available.")
    jdir = storage.job_dir(job_id)
    if name is None and len(outputs) > 1:
        archive = jdir / "konvert-results.zip"
        if not archive.exists():
            with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
                for out in outputs:
                    zf.write(jdir / out, arcname=out)
        return _attachment(archive, "konvert-results.zip")
    chosen = name or outputs[0]
    if chosen not in outputs:
        raise NotFoundError("File not found.")
    path = jdir / chosen
    if not path.is_file():
        raise NotFoundError("The result has expired.")
    return _attachment(path, chosen)


def _attachment(path: Any, filename: str) -> FileResponse:
    return FileResponse(path, filename=filename, media_type="application/octet-stream")


@router.delete("/{job_id}", status_code=204)
def delete_job(
    job_id: str, owner: str = Depends(get_owner), storage: LocalStorage = Depends(get_storage)
) -> Response:
    """Cancel if running, and delete all files for this job right away."""
    with session_scope() as db:
        job = _get_owned(db, job_id, owner)
        was_active, task_id, operation_id = (
            job.status in ACTIVE_STATES,
            job.task_id,
            job.operation_id,
        )
        job.status, job.outputs, job.updated_at = "cancelled", [], utcnow()
    if was_active and task_id:
        celery_app.control.revoke(task_id, terminate=True)
    storage.delete("jobs", job_id)
    op = get_registry().get(operation_id)
    if op is not None:
        scrub_secrets(job_id, op.secret_params)
    return Response(status_code=204)
