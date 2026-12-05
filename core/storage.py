"""Storage abstraction. `LocalStorage` keeps everything under one root with random ids.

Layout::

    <root>/uploads/<id>/{meta.json, chunks/<n>.part}   in-progress uploads
    <root>/files/<id>/{meta.json, <sanitized name>}    completed uploads
    <root>/jobs/<id>/<output files>                    job outputs

A future S3/MinIO backend only needs to implement `Storage`.
"""

from __future__ import annotations

import json
import re
import secrets
import shutil
import time
import unicodedata
from abc import ABC, abstractmethod
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from core.errors import NotFoundError

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
_BAD_CHARS = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*]')
MAX_NAME_BYTES = 150


def new_id() -> str:
    """Unguessable url-safe id (128 bits)."""
    return secrets.token_urlsafe(16)


def is_valid_id(value: str) -> bool:
    return bool(_ID_RE.fullmatch(value))


def sanitize_filename(name: str, fallback: str = "file") -> str:
    """Return a safe basename: no path parts, no control chars, bounded length, NFC."""
    name = unicodedata.normalize("NFC", name or "")
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = _BAD_CHARS.sub("_", name).strip().lstrip(".").rstrip(". ")
    if not name:
        return fallback
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    ext = ext[:16]
    suffix = f".{ext}" if ext else ""
    budget = MAX_NAME_BYTES - len(suffix.encode())
    while len(stem.encode()) > budget:
        stem = stem[:-1]
    return (stem or fallback) + suffix


class Storage(ABC):
    """Operations the rest of the system needs from a file store."""

    @abstractmethod
    def upload_dir(self, upload_id: str) -> Path: ...

    @abstractmethod
    def file_dir(self, file_id: str) -> Path: ...

    @abstractmethod
    def job_dir(self, job_id: str) -> Path: ...

    @abstractmethod
    def delete(self, kind: str, item_id: str) -> None: ...

    @abstractmethod
    def purge_expired(self, ttl_seconds: int, protected: Iterable[str] = ()) -> list[str]: ...


class LocalStorage(Storage):
    KINDS = ("uploads", "files", "jobs")

    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()
        for kind in self.KINDS:
            (self.root / kind).mkdir(parents=True, exist_ok=True)

    def _dir(self, kind: str, item_id: str) -> Path:
        if kind not in self.KINDS or not is_valid_id(item_id):
            raise NotFoundError("Not found.")
        return self.root / kind / item_id

    def upload_dir(self, upload_id: str) -> Path:
        return self._dir("uploads", upload_id)

    def file_dir(self, file_id: str) -> Path:
        return self._dir("files", file_id)

    def job_dir(self, job_id: str) -> Path:
        return self._dir("jobs", job_id)

    def delete(self, kind: str, item_id: str) -> None:
        shutil.rmtree(self._dir(kind, item_id), ignore_errors=True)

    # --- small JSON helpers -------------------------------------------------
    @staticmethod
    def write_json(path: Path, data: dict[str, Any]) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(path)

    @staticmethod
    def read_json(path: Path) -> dict[str, Any]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError) as exc:
            raise NotFoundError("Not found.") from exc
        if not isinstance(data, dict):
            raise NotFoundError("Not found.")
        return data

    # --- TTL ----------------------------------------------------------------
    def purge_expired(self, ttl_seconds: int, protected: Iterable[str] = ()) -> list[str]:
        """Delete items whose last modification is older than the TTL.

        Ids in `protected` (e.g. inputs of queued/running jobs) are never removed.
        Returns the "kind/id" of everything removed.
        """
        keep = set(protected)
        cutoff = time.time() - ttl_seconds
        removed: list[str] = []
        for kind in self.KINDS:
            for entry in (self.root / kind).iterdir():
                if entry.name in keep or not entry.is_dir():
                    continue
                if _newest_mtime(entry) < cutoff:
                    shutil.rmtree(entry, ignore_errors=True)
                    removed.append(f"{kind}/{entry.name}")
        return removed


def _newest_mtime(path: Path) -> float:
    newest = path.stat().st_mtime
    for child in path.rglob("*"):
        try:
            newest = max(newest, child.stat().st_mtime)
        except FileNotFoundError:
            continue
    return newest


def get_storage() -> LocalStorage:
    from core.config import get_settings

    return LocalStorage(get_settings().data_dir)
