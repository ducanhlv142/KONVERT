"""Reading plain text files of unknown encoding."""

from __future__ import annotations

import unicodedata
from pathlib import Path

from core.errors import OperationFailed

_BOMS = ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16"))


def read_text(path: Path, max_bytes: int = 100_000_000) -> tuple[str, str]:
    """(text, encoding): what a byte order mark says, else UTF-8, else Windows-1258.

    Old Vietnamese files are often Windows-1258 with accents as separate characters; the text is
    composed again (NFC), so it looks and compares like text typed today.
    """
    if path.stat().st_size > max_bytes:
        raise OperationFailed(f"This file is too large (limit {max_bytes // 1_000_000} MB).")
    raw = path.read_bytes()
    encodings = [name for bom, name in _BOMS if raw.startswith(bom)] or ["utf-8", "cp1258"]
    for encoding in encodings:
        try:
            text = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\x00" in text:
            break
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        return (unicodedata.normalize("NFC", text) if encoding == "cp1258" else text), encoding
    raise OperationFailed("This file is not readable text.")
