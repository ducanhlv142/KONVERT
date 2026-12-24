"""Chunked upload: init -> PUT chunks (any order, resumable) -> complete."""

from __future__ import annotations

import math
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from apps.api.security import get_owner
from core.adapters import qpdf
from core.config import get_settings
from core.detect import detect
from core.errors import ConflictError, NotFoundError, TooLargeError, ValidationFailed
from core.storage import LocalStorage, get_storage, new_id, sanitize_filename
from core.ziplimits import check_zip

router = APIRouter(prefix="/uploads", tags=["uploads"])


class InitUpload(BaseModel):
    filename: str = Field(min_length=1, max_length=512)
    size: int = Field(ge=1)


def _load(storage: LocalStorage, upload_id: str, owner: str) -> tuple[dict[str, Any], Any]:
    udir = storage.upload_dir(upload_id)
    meta = storage.read_json(udir / "meta.json")
    if meta.get("owner") != owner:
        raise NotFoundError("Upload not found.")
    return meta, udir


@router.post("")
def init_upload(
    body: InitUpload, owner: str = Depends(get_owner), storage: LocalStorage = Depends(get_storage)
) -> dict[str, Any]:
    settings = get_settings()
    if body.size > settings.max_upload_bytes:
        raise TooLargeError(
            f"File too large (limit {settings.max_upload_bytes // (1024 * 1024)} MB)."
        )
    upload_id = new_id()
    udir = storage.upload_dir(upload_id)
    (udir / "chunks").mkdir(parents=True)
    total = math.ceil(body.size / settings.chunk_size)
    storage.write_json(
        udir / "meta.json",
        {
            "owner": owner,
            "name": sanitize_filename(body.filename),
            "size": body.size,
            "chunk_size": settings.chunk_size,
            "total_chunks": total,
        },
    )
    return {"upload_id": upload_id, "chunk_size": settings.chunk_size, "total_chunks": total}


@router.get("/{upload_id}")
def upload_status(
    upload_id: str, owner: str = Depends(get_owner), storage: LocalStorage = Depends(get_storage)
) -> dict[str, Any]:
    meta, udir = _load(storage, upload_id, owner)
    received = sorted(int(p.stem) for p in (udir / "chunks").glob("*.part"))
    return {"total_chunks": meta["total_chunks"], "received": received}


@router.delete("/{upload_id}", status_code=204)
def cancel_upload(
    upload_id: str, owner: str = Depends(get_owner), storage: LocalStorage = Depends(get_storage)
) -> None:
    """Forget an unfinished upload. A finished one is a file: DELETE /api/files/{id}."""
    _load(storage, upload_id, owner)
    storage.delete("uploads", upload_id)


@router.put("/{upload_id}/chunks/{index}", status_code=204)
async def put_chunk(
    upload_id: str,
    index: int,
    request: Request,
    owner: str = Depends(get_owner),
    storage: LocalStorage = Depends(get_storage),
) -> None:
    meta, udir = _load(storage, upload_id, owner)
    if not 0 <= index < meta["total_chunks"]:
        raise ValidationFailed("Invalid chunk index.")
    expected = (
        meta["size"] - index * meta["chunk_size"]
        if index == meta["total_chunks"] - 1
        else meta["chunk_size"]
    )
    tmp = udir / "chunks" / f"{index}.tmp"
    written = 0
    try:
        with tmp.open("wb") as fh:
            async for part in request.stream():
                written += len(part)
                if written > expected:
                    raise TooLargeError("Chunk is larger than expected.")
                fh.write(part)
        if written != expected:
            raise ValidationFailed("Chunk is smaller than expected.")
        tmp.replace(udir / "chunks" / f"{index}.part")  # atomic: only complete chunks count
    finally:
        tmp.unlink(missing_ok=True)


@router.post("/{upload_id}/complete")
def complete_upload(
    upload_id: str, owner: str = Depends(get_owner), storage: LocalStorage = Depends(get_storage)
) -> dict[str, Any]:
    meta, udir = _load(storage, upload_id, owner)
    chunks = udir / "chunks"
    missing = [i for i in range(meta["total_chunks"]) if not (chunks / f"{i}.part").is_file()]
    if missing:
        raise ConflictError(f"{len(missing)} chunk(s) missing; resume the upload.")

    # The upload id doubles as the file id; completed files live in their own directory.
    fdir = storage.file_dir(upload_id)
    fdir.mkdir(parents=True, exist_ok=True)
    stored_name = meta["name"]
    target = fdir / stored_name
    with target.open("wb") as out:
        for i in range(meta["total_chunks"]):
            with (chunks / f"{i}.part").open("rb") as part:
                while block := part.read(1024 * 1024):
                    out.write(block)
    if target.stat().st_size != meta["size"]:
        storage.delete("files", upload_id)
        raise ValidationFailed("Assembled file has the wrong size.")

    try:
        check_zip(target)
    except ValidationFailed:
        storage.delete("files", upload_id)
        raise
    detected = detect(target, meta["name"])
    info = {
        "file_id": upload_id,
        "owner": owner,
        "name": meta["name"],
        "stored_name": stored_name,
        "size": meta["size"],
        "extension": detected.extension,
        "mime": detected.mime,
        "confidence": detected.confidence,
        "extension_mismatch": detected.extension_mismatch,
    }
    if detected.extension == "pdf":
        pdf = qpdf.pdf_info(target)
        info.update(pages=pdf.pages, encrypted=pdf.encrypted)
    storage.write_json(fdir / "meta.json", info)
    storage.delete("uploads", upload_id)
    return public_file(info)


def public_file(info: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in info.items() if k not in ("owner", "stored_name")}
