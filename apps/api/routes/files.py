from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Response

from apps.api.routes.uploads import public_file
from apps.api.security import get_owner
from core.adapters import preview
from core.errors import ConflictError, NotFoundError
from core.storage import LocalStorage, get_storage

router = APIRouter(prefix="/files", tags=["files"])


def load_owned_file(storage: LocalStorage, file_id: str, owner: str) -> dict[str, Any]:
    info = storage.read_json(storage.file_dir(file_id) / "meta.json")
    if info.get("owner") != owner:
        raise NotFoundError("File not found.")
    return info


@router.get("/{file_id}")
def get_file(
    file_id: str, owner: str = Depends(get_owner), storage: LocalStorage = Depends(get_storage)
) -> dict[str, Any]:
    return public_file(load_owned_file(storage, file_id, owner))


@router.delete("/{file_id}", status_code=204)
def delete_file(
    file_id: str, owner: str = Depends(get_owner), storage: LocalStorage = Depends(get_storage)
) -> Response:
    load_owned_file(storage, file_id, owner)
    storage.delete("files", file_id)
    return Response(status_code=204)


@router.get("/{file_id}/pages/{page}/thumb")
def page_thumbnail(
    file_id: str,
    page: int,
    w: int = Query(200, ge=60, le=800),
    owner: str = Depends(get_owner),
    storage: LocalStorage = Depends(get_storage),
) -> Response:
    """PNG preview of one PDF page (1-based), cached next to the file until the TTL removes it."""
    info = load_owned_file(storage, file_id, owner)
    if info["extension"] != "pdf":
        raise ConflictError("Previews are only available for PDF files.")
    if info.get("encrypted"):
        raise ConflictError("This PDF is password-protected.")
    if not 1 <= page <= (info.get("pages") or 0):
        raise NotFoundError("Page not found.")
    fdir = storage.file_dir(file_id)
    cache = fdir / "thumbs" / f"{page}_{w}.png"
    if not cache.is_file():
        png = preview.render("pdf", fdir / info["stored_name"], w, page - 1)
        cache.parent.mkdir(exist_ok=True)
        tmp = cache.with_suffix(".tmp")
        tmp.write_bytes(png)
        tmp.replace(cache)
    return Response(
        cache.read_bytes(),
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=3600"},
    )


PREVIEW_IMAGE_EXTS = {
    "jpg", "png", "webp", "avif", "heic", "tiff", "bmp", "gif", "ico", "icns", "jp2", "tga",
    "ppm", "pgm", "pbm", "pnm", "pcx", "qoi", "psd", "dds",
}  # fmt: skip


@router.get("/{file_id}/preview")
def file_preview(
    file_id: str,
    w: int = Query(120, ge=40, le=800),
    owner: str = Depends(get_owner),
    storage: LocalStorage = Depends(get_storage),
) -> Response:
    """Small PNG preview: page 1 for PDFs, the picture itself for images (cached until TTL)."""
    info = load_owned_file(storage, file_id, owner)
    ext = info["extension"]
    fdir = storage.file_dir(file_id)
    cache = fdir / "thumbs" / f"preview_{w}.png"
    if not cache.is_file():
        source = fdir / info["stored_name"]
        if ext == "pdf":
            if info.get("encrypted") or not info.get("pages"):
                raise ConflictError("No preview available.")
            png = preview.render("pdf", source, w, 0)
        elif ext == "svg":
            png = preview.render("svg", source, w)
        elif ext in PREVIEW_IMAGE_EXTS:
            png = preview.render("image", source, w)
        else:
            raise ConflictError("No preview available for this file type.")
        cache.parent.mkdir(exist_ok=True)
        tmp = cache.with_suffix(".tmp")
        tmp.write_bytes(png)
        tmp.replace(cache)
    return Response(
        cache.read_bytes(),
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=3600"},
    )
