"""Format detection by magic bytes, with the file extension as a weaker fallback.

Phase 5 adds AI-assisted detection for ambiguous or mislabelled files; callers
should treat `confidence == "low"` as the cue to ask for more help.
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from core import ole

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
    "odg": "application/vnd.oasis.opendocument.graphics",
}

# Zip files of other programs, known by the names of the files inside.
_IN_ZIP = [
    (r"visio/.+", "vsdx", "application/vnd.ms-visio.drawing"),
    (r".+\.fdseq", "xps", "application/vnd.ms-xpsdocument"),
    (r"content/(riffdata\.cdr|root\.dat)", "cdr", "application/vnd.corel-draw"),
    (r"([^/]+\.key/)?((index|presentation)\.apxl(\.gz)?|Index/Slide.*\.iwa)|[^/]+\.key/Index\.zip", "key", "application/vnd.apple.keynote"),
    (r"([^/]+/)?(index\.xml(\.gz)?|Index/Document\.iwa|Index\.zip)", "pages",
     "application/vnd.apple.pages"),
]  # fmt: skip

# Old compound files (OLE2), known by the names of their streams.
_IN_OLE = [
    ("WordDocument", "doc", "application/msword"),
    ("Workbook", "xls", "application/vnd.ms-excel"),
    ("Book", "xls", "application/vnd.ms-excel"),
    ("PowerPoint Document", "ppt", "application/vnd.ms-powerpoint"),
    ("VisioDocument", "vsd", "application/vnd.visio"),
    ("PageMaker", "pmd", "application/vnd.pagemaker"),
    ("Quill", "pub", "application/vnd.ms-publisher"),
    ("\x03Internal", "pub", "application/vnd.ms-publisher"),
    ("__properties_version1.0", "msg", "application/vnd.ms-outlook"),
]

# File names that say the same thing as the format found: other spellings, and Office templates or
# macro files, which are the same document format inside.
_ALIASES = {
    "jpg": ("jpeg", "jpe", "jfif"), "tiff": ("tif",), "heic": ("heif",),
    "docx": ("docm", "dotx", "dotm"), "xlsx": ("xlsm", "xltx", "xltm"),
    "pptx": ("pptm", "ppsx", "ppsm", "potx", "potm"),
    "odt": ("ott",), "ods": ("ots",), "odp": ("otp",),
    "jp2": ("j2k", "jpx", "jpf"), "gz": ("tgz",), "bz2": ("tbz2", "tbz"), "xz": ("txz",),
    "mpg": ("mpeg", "vob"), "ts": ("mts", "m2ts"), "3gp": ("3g2",), "aiff": ("aif", "aifc"),
    "vsd": ("vst",), "vsdx": ("vstx", "vsdm", "vstm"), "odg": ("otg",), "xps": ("oxps",),
    "pmd": ("pm6", "p65", "pmt"), "wpd": ("wp", "wp5", "wp6"), "key": ("keynote",),
    "doc": ("wps", "dot"), "xls": ("et", "xlt"), "ppt": ("dps", "pps", "pot"),
    "wmv": ("asf",), "vcf": ("vcard",), "ics": ("ical", "ifb"),
}  # fmt: skip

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
    (b"\x00\x00\x01\x00", 0, "ico", "image/vnd.microsoft.icon"),
    (b"icns", 0, "icns", "image/icns"),
    (b"\x00\x00\x00\x0cjP  \r\n\x87\n", 0, "jp2", "image/jp2"),
    (b"\xff\x4f\xff\x51", 0, "jp2", "image/jp2"),
    (b"8BPS", 0, "psd", "image/vnd.adobe.photoshop"),
    (b"qoif", 0, "qoi", "image/qoi"),
    (b"DDS ", 0, "dds", "image/vnd.ms-dds"),
    (b"\x30\x26\xb2\x75\x8e\x66\xcf\x11", 0, "wmv", "video/x-ms-wmv"),
    (b"FLV\x01", 0, "flv", "video/x-flv"),
    (b"\x00\x00\x01\xba", 0, "mpg", "video/mpeg"),
    (b"#!AMR", 0, "amr", "audio/amr"),
    (b"caff", 0, "caf", "audio/x-caf"),
    (b".snd", 0, "au", "audio/basic"),
    (b"MAC ", 0, "ape", "audio/x-ape"),
    (b"wvpk", 0, "wv", "audio/x-wavpack"),
    (b"wOFF", 0, "woff", "font/woff"),
    (b"wOF2", 0, "woff2", "font/woff2"),
    (b"OTTO", 0, "otf", "font/otf"),
    (b"ttcf", 0, "ttc", "font/collection"),
    (b"BZh", 0, "bz2", "application/x-bzip2"),
    (b"\xfd7zXZ\x00", 0, "xz", "application/x-xz"),
    (b"\x28\xb5\x2f\xfd", 0, "zst", "application/zstd"),
    (b"Rar!\x1a\x07", 0, "rar", "application/vnd.rar"),
    (b"MSCF", 0, "cab", "application/vnd.ms-cab-compressed"),
    (b"ustar", 257, "tar", "application/x-tar"),
    (b"ITOLITLS", 0, "lit", "application/x-ms-reader"),
    (b"L\x00R\x00F\x00", 0, "lrf", "application/x-sony-bbeb"),
    (b" EMF", 40, "emf", "image/emf"),
    (b"\xd7\xcd\xc6\x9a", 0, "wmf", "image/wmf"),
    (b"\x01\x00\x09\x00\x00\x03", 0, "wmf", "image/wmf"),
    (b"\x01\x00\x09\x00\x00\x01", 0, "wmf", "image/wmf"),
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
    "ogv": "video/ogg", "wma": "audio/x-ms-wma", "ac3": "audio/ac3",
    "tga": "image/x-tga", "pcx": "image/x-pcx", "ppm": "image/x-portable-anymap",
    "pgm": "image/x-portable-anymap", "pbm": "image/x-portable-anymap",
    "pnm": "image/x-portable-anymap",
    "tsv": "text/tab-separated-values", "jsonl": "application/x-ndjson",
    "ndjson": "application/x-ndjson", "xml": "application/xml", "yaml": "application/yaml",
    "yml": "application/yaml", "toml": "application/toml",
    "markdown": "text/markdown", "htm": "text/html", "rst": "text/x-rst", "tex": "text/x-tex",
    "org": "text/x-org", "ipynb": "application/x-ipynb+json", "typ": "text/x-typst",
    "mediawiki": "text/x-mediawiki", "wiki": "text/x-mediawiki", "textile": "text/x-textile",
    "opml": "text/x-opml", "adoc": "text/x-asciidoc",
    "srt": "application/x-subrip", "vtt": "text/vtt", "ass": "text/x-ssa", "ssa": "text/x-ssa",
    "pdb": "application/vnd.palm", "cbz": "application/vnd.comicbook+zip",
    "cbr": "application/vnd.comicbook-rar", "vcf": "text/vcard", "ics": "text/calendar",
    "emz": "image/x-emz", "wmz": "image/x-wmz", "svgz": "image/svg+xml-compressed",
    "numbers": "application/vnd.apple.numbers", "fodt": "application/vnd.oasis.opendocument.text-flat-xml",
    "fods": "application/vnd.oasis.opendocument.spreadsheet-flat-xml",
    "fodp": "application/vnd.oasis.opendocument.presentation-flat-xml",
    "fodg": "application/vnd.oasis.opendocument.graphics-flat-xml",
}  # fmt: skip


@dataclass(frozen=True)
class Detected:
    extension: str
    mime: str
    confidence: Confidence
    extension_mismatch: bool = False


# Extensions that legitimately share the magic bytes of a more general format.
_SAME_CONTAINER = {
    "mp4": ("m4a", "m4v", "mov"), "m4a": ("mp4",), "ogg": ("opus", "oga", "ogv"),
    "mobi": ("azw3", "azw"), "wmv": ("wma",), "zip": ("cbz",), "rar": ("cbr",),
    "gz": ("emz", "wmz", "svgz"), "pages": ("numbers", "key"),
}  # fmt: skip


def detect(path: Path, claimed_name: str | None = None) -> Detected:
    """Identify `path`. `claimed_name` (the user's filename) only informs the fallback."""
    claimed_ext = (claimed_name or path.name).rpartition(".")[2].lower()
    with path.open("rb") as fh:
        head = fh.read(4096)

    found = _from_magic(head, path)
    if found is not None and found[0] == "ole":
        found = _ole_kind(path) or found
        if found[0] == "ole" and claimed_ext in ("doc", "xls", "ppt"):
            found = (claimed_ext, _EXT_MIME[claimed_ext])
    if found is not None and claimed_ext == "zip" and found[0] in {row[1] for row in _IN_ZIP}:
        found = ("zip", "application/zip")  # any archive may hold files with these names
    if found is not None and claimed_ext in _SAME_CONTAINER.get(found[0], ()):
        found = (claimed_ext, _EXT_MIME.get(claimed_ext, found[1]))
    if found is not None:
        ext, mime = found
        same = claimed_ext == ext or claimed_ext in _ALIASES.get(ext, ())
        return Detected(ext, mime, "high", extension_mismatch=not same and claimed_ext in _known())

    if flat := re.search(rb"<office:document\s[^>]*office:mimetype=\"([\w./-]+)\"", head):
        for ext, mime in _ODF.items():
            if flat[1].decode() == mime:
                return Detected(f"f{ext}", _EXT_MIME[f"f{ext}"], "high")

    if _looks_like_svg(head):
        return Detected(
            "svg", "image/svg+xml", "high", extension_mismatch=claimed_ext not in ("svg", "")
        )

    start = head.lstrip(b"\xef\xbb\xbf\r\n\t ")[:15].upper()
    for mark, ext in ((b"BEGIN:VCARD", "vcf"), (b"BEGIN:VCALENDAR", "ics")):
        if start.startswith(mark):
            return Detected(ext, _EXT_MIME[ext], "high")

    if b"<FictionBook" in head[:2048]:
        return Detected("fb2", "application/x-fictionbook+xml", "high")

    if _looks_like_dxf(head):
        return Detected("dxf", "image/vnd.dxf", "high")

    if claimed_ext in _EXT_MIME:
        return Detected(claimed_ext, _EXT_MIME[claimed_ext], "medium")
    if _is_text(head):
        return Detected("txt", "text/plain", "low")
    return Detected(claimed_ext or "bin", "application/octet-stream", "low")


def extensions_of(mimes: list[str]) -> list[str]:
    """File name extensions for MIME types, to show people what an operation takes and gives."""
    pairs = [(m[2], m[3]) for m in _MAGIC] + list(_OOXML.values()) + list(_ODF.items())
    pairs += [row[1:] for row in _IN_ZIP + _IN_OLE]
    pairs += list(_EXT_MIME.items()) + _OTHER
    found = [ext for mime in mimes for ext, known in pairs if known == mime]
    return list(dict.fromkeys(found))


# Recognised in `_from_magic` by more than a fixed mark.
_OTHER = [
    ("avif", "image/avif"), ("ttf", "font/ttf"), ("aiff", "audio/x-aiff"), ("ts", "video/mp2t"),
    ("3gp", "video/3gpp"), ("zip", "application/zip"), ("iso", "application/x-iso9660-image"),
    ("cmx", "image/x-cmx"), ("wpd", "application/vnd.wordperfect"), ("wpg", "image/x-wpg"),
]  # fmt: skip


def _known() -> set[str]:
    more = {row[1] for row in _IN_ZIP + _IN_OLE} | set(_ODF)
    return set(_EXT_MIME) | {m[2] for m in _MAGIC} | {v[0] for v in _OOXML.values()} | more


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
        if brand[:2] == b"3g":
            return "3gp", "video/3gpp"
        return "mp4", "video/mp4"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp", "image/webp"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "wav", "audio/x-wav"
    if head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        return "avi", "video/x-msvideo"
    if head[:4] == b"RIFF" and head[8:11] in (b"CDR", b"cdr"):
        return "cdr", "application/vnd.corel-draw"
    if head[:4] == b"RIFF" and head[8:12] == b"CMX1":
        return "cmx", "image/x-cmx"
    if head[:4] == b"\xffWPC":  # all files of WordPerfect start like this; the kind is in byte 9
        if head[9:10] == b"\x16":
            return "wpg", "image/x-wpg"
        if head[9:10] == b"\x0a":
            return "wpd", "application/vnd.wordperfect"
    if head[:4] == b"FORM" and head[8:12] in (b"AIFF", b"AIFC"):
        return "aiff", "audio/x-aiff"
    if _is_transport_stream(head):
        return "ts", "video/mp2t"
    if head[:4] in (b"\x00\x01\x00\x00", b"true") and _has_font_tables(head):
        return "ttf", "font/ttf"
    if head[60:68] in (b"BOOKMOBI", b"TEXtREAd", b"PNRdPPrs", b"zTXTGPlm", b"DataPlkr"):
        if head[60:68] == b"BOOKMOBI" or _has_mobi_header(path, head):
            return "mobi", "application/x-mobipocket-ebook"
        return "pdb", _EXT_MIME["pdb"]  # a book for Palm handhelds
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
    if not any(head[:16]) and _is_disc_image(path):
        return "iso", "application/x-iso9660-image"
    for magic, offset, ext, mime in _MAGIC:
        if head[offset : offset + len(magic)] == magic:
            return ext, mime
    return None


def _is_disc_image(path: Path) -> bool:
    with path.open("rb") as file:
        file.seek(32769)  # after 16 empty sectors
        return file.read(5) == b"CD001"


def _has_mobi_header(path: Path, head: bytes) -> bool:
    """The oldest Kindle books have the same type as PalmDOC, but this mark in their first record."""
    with path.open("rb") as file:
        file.seek(int.from_bytes(head[78:82], "big") + 16)
        return file.read(4) == b"MOBI"


def _is_transport_stream(head: bytes) -> bool:
    """MPEG-TS: a sync byte at the start of every packet (188 bytes, or 192 from camcorders)."""
    return any(
        len(head) > start + 3 * size and all(head[start + i * size] == 0x47 for i in range(4))
        for start, size in ((0, 188), (4, 192))
    )


def _has_font_tables(head: bytes) -> bool:
    """The first entries of the table directory are four-letter names."""
    count = int.from_bytes(head[4:6], "big")
    names = [head[12 + 16 * i : 16 + 16 * i] for i in range(min(count, 4))]
    return 0 < count < 200 and all(len(n) == 4 and all(32 <= b < 127 for b in n) for n in names)


def _zip_kind(path: Path) -> tuple[str, str]:
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            if "mimetype" in names:
                mimetype = zf.read("mimetype")[:100].decode("ascii", "ignore")
                if mimetype == "application/epub+zip":
                    return "epub", mimetype
                for ext, odf in _ODF.items():
                    if mimetype in (odf, f"{odf}-template"):
                        return ext, odf
            for prefix, kind in _OOXML.items():
                if any(n.startswith(prefix) for n in names) and "[Content_Types].xml" in names:
                    return kind
            for pattern, ext, mime in _IN_ZIP:
                if any(re.fullmatch(pattern, n, re.I) for n in names):
                    return ext, mime
    except (zipfile.BadZipFile, OSError):
        pass
    return "zip", "application/zip"


def _ole_kind(path: Path) -> tuple[str, str] | None:
    streams = ole.names(path)
    return next(((ext, mime) for name, ext, mime in _IN_OLE if name in streams), None)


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
