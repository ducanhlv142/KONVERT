from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Response

from apps.api.routes.uploads import public_file
from apps.api.security import get_owner
from core.errors import NotFoundError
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
