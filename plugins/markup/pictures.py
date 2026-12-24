"""Pictures of a document: find them in the source file and hand them to the result."""

from __future__ import annotations

import base64
import binascii
import re
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import unquote

from core.adapters import mupdf, pandoc
from core.errors import KonvertError

_DATA = re.compile(r"data:(image/[\w.+-]+)(?:;[\w=-]+)*;base64,(.+)", re.S)
_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/svg+xml": "svg",
        "image/webp": "webp", "image/bmp": "bmp", "image/tiff": "tiff", "image/x-emf": "emf",
        "image/x-wmf": "wmf"}  # fmt: skip
_MIME = {ext: mime for mime, ext in _EXT.items()} | {"jpeg": "image/jpeg"}
MAX_BYTES = 50_000_000


def _images(tree: dict[str, Any]) -> list[dict[str, Any]]:
    return [n for n in pandoc.walk(tree) if n["t"] == "Image"]


def _from_archive(path: Path, wanted: str) -> bytes | None:
    """A picture inside a DOCX, ODT or EPUB, named by the end of its path."""
    wanted = unquote(wanted).lstrip("./")
    try:
        with zipfile.ZipFile(path) as zf:
            for info in zf.infolist():
                if info.filename == wanted or info.filename.endswith("/" + wanted):
                    return zf.read(info) if info.file_size <= MAX_BYTES else None
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError):
        return None
    return None


def _load(target: str, src: Path) -> tuple[bytes, str] | None:
    """(content, extension), or None if the picture is not inside the source file."""
    if match := _DATA.fullmatch(target):
        try:
            return base64.b64decode(unquote(match[2])), _EXT.get(match[1], "")
        except binascii.Error:
            return None
    data = _from_archive(src, target) if zipfile.is_zipfile(src) else None
    ext = PurePosixPath(target).suffix.lstrip(".").lower()
    return (data, ext) if data is not None else None


def as_files(tree: dict[str, Any], src: Path, folder: Path, stem: str) -> list[Path]:
    """Write the pictures next to a text document and point to them."""
    written: dict[str, Path] = {}
    for node in _images(tree):
        target = node["c"][2]
        original = target[0]
        if original not in written:
            found = _load(original, src)
            if found is None or not found[1]:
                continue
            name = re.sub(r"[\s()\[\]]+", "_", stem)  # brackets and spaces would break the link
            path = folder / f"{name}_{len(written) + 1}.{found[1]}"
            path.write_bytes(found[0])
            written[original] = path
        target[0] = written[original].name
    return list(written.values())


def embed(tree: dict[str, Any], src: Path, *, web: bool) -> int:
    """Put the pictures into the document itself. Returns how many could not be included.

    `web`: the result is HTML, where a link to a picture elsewhere still works.
    """
    missing = 0
    for node in _images(tree):
        attributes, caption, target = node["c"]
        found = _load(target[0], src)
        if found and found[1] == "svg" and not web:  # Word needs a bitmap
            found = _rasterised(found[0])
        if found and found[1] in _MIME:
            data = base64.b64encode(found[0]).decode("ascii")
            target[0] = f"data:{_MIME[found[1]]};base64,{data}"
        elif not web or not re.match(r"https?://", target[0]):
            missing += 1
            node["t"], node["c"] = "Span", [["", [], []], caption or [{"t": "Str", "c": "…"}]]
    return missing


def _rasterised(svg: bytes) -> tuple[bytes, str] | None:

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "picture.svg"
        path.write_bytes(svg)
        try:
            return mupdf.render_svg_png(path, 192), "png"
        except KonvertError:
            return None
