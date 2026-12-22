"""Refuse zip-based files (Office, ODF, EPUB, plain zip) that would expand into something huge.

Checks the sizes declared in the central directory, before any program opens the file. A file
can lie about them; Python's `zipfile` stops at the declared size, but other readers (LibreOffice,
Calibre) do their own parsing, so this is one layer, not a guarantee.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

from core.config import get_settings
from core.errors import ValidationFailed

_RATIO_FROM_BYTES = 50 * 1024 * 1024  # small entries may compress well; big ones must not
_MAX_RATIO = 200


def check_zip(path: Path) -> None:
    """Raise ValidationFailed for a zip that is a likely decompression bomb. No-op for non-zips."""
    if not zipfile.is_zipfile(path):
        return
    s = get_settings()
    try:
        with zipfile.ZipFile(path) as zf:
            infos = zf.infolist()
    except (zipfile.BadZipFile, OSError, NotImplementedError):
        return  # unreadable archives are rejected later with a normal "damaged file" message
    if len(infos) > s.max_zip_entries:
        raise ValidationFailed(f"This archive has too many entries (limit {s.max_zip_entries}).")
    total = 0
    for info in infos:
        total += info.file_size
        big = info.file_size >= _RATIO_FROM_BYTES
        if big and info.file_size > _MAX_RATIO * max(info.compress_size, 1):
            raise ValidationFailed("This archive is compressed far beyond a normal file.")
        if total > s.max_unzipped_bytes:
            raise ValidationFailed("This archive would expand to too much data.")
