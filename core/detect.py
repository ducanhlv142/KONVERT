"""Format detection by magic bytes, with the file extension as a weaker fallback.

Phase 5 adds AI-assisted detection for ambiguous or mislabelled files; callers
should treat `confidence == "low"` as the cue to ask for more help.
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

Confidence = Literal["high", "medium", "low"]

_OOXML = {
    "word/": ("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "xl/": ("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "ppt/": ("pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
}

_ODF = {
    "odt": "application/vnd.oasis.opendocument.text",
    "ods": "application/vnd.oasis.opendocument.spreadsheet",
    "odp": "application/vnd.oasis.opendocument.presentation",
}

_MAGIC: list[tuple[bytes, int, str, str]] = [
    (b"%PDF-", 0, "pdf", "application/pdf"),
    (b"{\\rtf", 0, "rtf", "application/rtf"),
    (b"\x89PNG\r\n\x1a\n", 0, "png", "image/png"),
    (b"\xff\xd8\xff", 0, "jpg", "image/jpeg"),
    (b"GIF87a", 0, "gif", "image/gif"),
    (b"GIF89a", 0, "gif", "image/gif"),
    (b"II*\x00", 0, "tiff", "image/tiff"),
    (b"MM\x00*", 0, "tiff", "image/tiff"),
    (b"BM", 0, "bmp", "image/bmp"),
    (b"\x7fELF", 0, "elf", "application/x-executable"),
    (b"MZ", 0, "exe", "application/x-msdownload"),
    (b"7z\xbc\xaf\x27\x1c", 0, "7z", "application/x-7z-compressed"),
    (b"\x1f\x8b", 0, "gz", "application/gzip"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", 0, "ole", "application/x-ole-storage"),
    (b"ID3", 0, "mp3", "audio/mpeg"),
    (b"OggS", 0, "ogg", "audio/ogg"),
    (b"fLaC", 0, "flac", "audio/flac"),
    (b"AC10", 0, "dwg", "image/vnd.dwg"),
]

_EXT_MIME = {
    "txt": "text/plain", "md": "text/markdown", "csv": "text/csv", "json": "application/json",
    "html": "text/html", "svg": "image/svg+xml", "dxf": "image/vnd.dxf", "epub": "application/epub+zip",
    "doc": "application/msword", "xls": "application/vnd.ms-excel", "ppt": "application/vnd.ms-powerpoint",
    "docm": "application/vnd.ms-word.document.macroenabled.12",
    "odt": "application/vnd.oasis.opendocument.text", "heic": "image/heic", "webp": "image/webp",
    "mp4": "video/mp4", "mov": "video/quicktime", "wav": "audio/x-wav",
    "m4a": "audio/mp4", "mkv": "video/x-matroska", "webm": "video/webm",
    "avi": "video/x-msvideo", "mp3": "audio/mpeg", "aac": "audio/aac",
    "mobi": "application/x-mobipocket-ebook", "azw3": "application/vnd.amazon.ebook",
    "azw": "application/vnd.amazon.ebook", "fb2": "application/x-fictionbook+xml",
    "ogg": "audio/ogg", "opus": "audio/ogg", "oga": "audio/ogg", "m4v": "video/mp4", "flac": "audio/flac",
}  # fmt: skip


@dataclass(frozen=True)
class Detected:
    extension: str
    mime: str
    confidence: Confidence
    extension_mismatch: bool = False


# Extensions that legitimately share the magic bytes of a more general format.
_SAME_CONTAINER = {
    "mp4": ("m4a", "m4v", "mov"), "m4a": ("mp4",), "ogg": ("opus", "oga"),
    "mobi": ("azw3", "azw"),
}  # fmt: skip


def detect(path: Path, claimed_name: str | None = None) -> Detected:
    """Identify `path`. `claimed_name` (the user's filename) only informs the fallback."""
    claimed_ext = (claimed_name or path.name).rpartition(".")[2].lower()
    with path.open("rb") as fh:
        head = fh.read(4096)

    found = _from_magic(head, path)
    if found is not None and found[0] == "ole" and claimed_ext in ("doc", "xls", "ppt"):
        found = (claimed_ext, _EXT_MIME[claimed_ext])  # legacy Office shares one container magic
    if found is not None and claimed_ext in _SAME_CONTAINER.get(found[0], ()):
        found = (claimed_ext, _EXT_MIME.get(claimed_ext, found[1]))
    if found is not None:
        ext, mime = found
        same = claimed_ext == ext or (ext == "jpg" and claimed_ext == "jpeg")
        return Detected(ext, mime, "high", extension_mismatch=not same and claimed_ext in _known())

    if _looks_like_svg(head):
        return Detected(
            "svg", "image/svg+xml", "high", extension_mismatch=claimed_ext not in ("svg", "")
        )

    if b"<FictionBook" in head[:2048]:
        return Detected("fb2", "application/x-fictionbook+xml", "high")

    if _looks_like_dxf(head):
        return Detected("dxf", "image/vnd.dxf", "high")

    if claimed_ext in _EXT_MIME:
        return Detected(claimed_ext, _EXT_MIME[claimed_ext], "medium")
    if _is_text(head):
        return Detected("txt", "text/plain", "low")
    return Detected(claimed_ext or "bin", "application/octet-stream", "low")


def _known() -> set[str]:
    return set(_EXT_MIME) | {m[2] for m in _MAGIC} | {v[0] for v in _OOXML.values()}


def _from_magic(head: bytes, path: Path) -> tuple[str, str] | None:
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in (b"avif", b"avis"):
            return "avif", "image/avif"
        if brand in (b"heic", b"heix", b"mif1", b"heim", b"hevc", b"hevx", b"msf1"):
            return "heic", "image/heic"
        if brand in (b"M4A ", b"M4B "):
            return "m4a", "audio/mp4"
        if brand == b"qt  ":
            return "mov", "video/quicktime"
        return "mp4", "video/mp4"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp", "image/webp"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "wav", "audio/x-wav"
    if head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        return "avi", "video/x-msvideo"
    if head[60:68] in (b"BOOKMOBI", b"TEXtREAd"):  # Palm database of a Kindle book
        return "mobi", "application/x-mobipocket-ebook"
    if head[:4] == b"\x1a\x45\xdf\xa3":  # EBML: the doctype tells WebM from Matroska
        webm = b"webm" in head[:64]
        return ("webm", "video/webm") if webm else ("mkv", "video/x-matroska")
    # MPEG audio frames without an ID3 tag (MP3, then AAC in ADTS).
    if head[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "mp3", "audio/mpeg"
    if head[:2] in (b"\xff\xf1", b"\xff\xf9"):
        return "aac", "audio/aac"
    if head[:4] == b"PK\x03\x04":
        return _zip_kind(path)
    for magic, offset, ext, mime in _MAGIC:
        if head[offset : offset + len(magic)] == magic:
            return ext, mime
    return None


def _zip_kind(path: Path) -> tuple[str, str]:
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            if "mimetype" in names:
                mimetype = zf.read("mimetype")[:100].decode("ascii", "ignore")
                if mimetype == "application/epub+zip":
                    return "epub", mimetype
                for ext, odf in _ODF.items():
                    if mimetype == odf:
                        return ext, odf
            for prefix, kind in _OOXML.items():
                if any(n.startswith(prefix) for n in names) and "[Content_Types].xml" in names:
                    return kind
    except (zipfile.BadZipFile, OSError):
        pass
    return "zip", "application/zip"


def _looks_like_dxf(head: bytes) -> bool:
    text = head.decode("utf-8", "ignore").replace("\r", "")
    return text.lstrip().startswith("0\nSECTION") or "\n0\nSECTION\n" in text[:200]


def _looks_like_svg(head: bytes) -> bool:
    text = head.decode("utf-8", "ignore").lstrip("\ufeff \r\n\t").lower()
    return "<svg" in text[:1024] and (
        text.startswith("<?xml") or text.startswith("<svg") or "<!doctype svg" in text[:200]
    )


def _is_text(head: bytes) -> bool:
    if b"\x00" in head:
        return False
    try:
        head.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True
