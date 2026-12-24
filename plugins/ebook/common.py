"""Reading the text and metadata of ebooks, to check that a conversion kept the words."""

from __future__ import annotations

import html
import re
import struct
import unicodedata
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from core.adapters import calibre, mupdf, officetext
from core.detect import detect
from core.errors import ValidationFailed
from core.registry import FidelityReport

EPUB = "application/epub+zip"
MOBI = "application/x-mobipocket-ebook"
AZW = "application/vnd.amazon.ebook"
FB2 = "application/x-fictionbook+xml"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
TXT = "text/plain"
PDF = "application/pdf"
LIT = "application/x-ms-reader"
LRF = "application/x-sony-bbeb"
PDB = "application/vnd.palm"
RTF = "application/rtf"
HTMLZ = "application/zip"

MAX_WORD_LOSS = 0.02  # share of the source's distinct words allowed to be missing in the result
MAX_ENTRY_BYTES = 50_000_000  # guard for our own reading of a zipped book
_MARKUP = re.compile(r"<(script|style|head)\b.*?</\1>", re.S | re.I)
_TAGS = re.compile(r"<[^>]+>")


def stem(path: Path, fallback: str = "book") -> str:
    return path.stem or fallback


def source_kind(path: Path, allowed: set[str]) -> str:
    """Real format of an uploaded file (by content where possible), or a clear refusal."""
    found = detect(path, path.name)
    ext = found.extension
    if ext in ("zip", "ole", "bin") or (ext == "txt" and found.confidence == "low"):
        ext = path.suffix.lstrip(".").lower() if ext != "txt" else "txt"
    if ext == "jpg":
        ext = "jpeg"
    if ext not in allowed:
        raise ValidationFailed(f"“{path.name}” is not a supported file for this operation.")
    return ext


def decode_text(path: Path) -> tuple[str, str]:
    """(text, encoding) of a plain-text book: UTF-8, else Windows-1258 (old Vietnamese files)."""
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1258"):
        try:
            return unicodedata.normalize("NFC", raw.decode(encoding)), encoding
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace"), "utf-8"


def _epub_text(path: Path) -> str:
    parts: list[str] = []
    total = 0
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            if not info.filename.lower().endswith((".xhtml", ".html", ".htm")):
                continue
            total += info.file_size
            if info.file_size > MAX_ENTRY_BYTES or total > 4 * MAX_ENTRY_BYTES:
                break
            raw = zf.read(info).decode("utf-8", "replace")
            parts.append(html.unescape(_TAGS.sub(" ", _MARKUP.sub(" ", raw))))
    return "\n".join(parts)


def _fb2_text(path: Path) -> str:
    try:
        root = ElementTree.parse(path).getroot()  # noqa: S314 - FB2 has no DTD to expand
    except ElementTree.ParseError:
        return ""
    texts: list[str] = []
    skip = {"binary", "description"}  # base64 pictures and metadata, not words of the book
    for child in list(root):
        if child.tag.rpartition("}")[2] in skip:
            root.remove(child)
    for node in root.iter():
        texts.append(node.text or "")
        texts.append(node.tail or "")
    return " ".join(texts)


def reading_args(path: Path, ext: str) -> list[str]:
    """A Palm file does not say which encoding it uses, and Calibre's guess has no Vietnamese."""
    if ext != "pdb":
        return []
    try:
        _palm_text(path.read_bytes()).decode("utf-8")
    except (ValueError, IndexError, struct.error):  # an older encoding or another kind of book
        return []
    return ["--input-encoding", "utf-8"]


def _palm_text(data: bytes) -> bytes:
    """Text of a PalmDOC file (up to a few hundred kilobytes, enough to recognise the encoding)."""
    if data[60:68] != b"TEXtREAd":
        raise ValueError("not PalmDOC")
    (count,) = struct.unpack_from(">H", data, 76)
    starts = [struct.unpack_from(">I", data, 78 + 8 * i)[0] for i in range(count)] + [len(data)]
    compression, _, _, records = struct.unpack_from(">HHIH", data, starts[0])
    if compression not in (1, 2):
        raise ValueError("unknown compression")
    text = bytearray()
    for i in range(1, min(records, 60, count - 1) + 1):
        record = data[starts[i] : starts[i + 1]]
        text += record if compression == 1 else _unpack_palm(record)
    return bytes(text[: text.rfind(b" ") + 1])  # not in the middle of a letter


def _unpack_palm(record: bytes) -> bytes:
    out = bytearray()
    i = 0
    while i < len(record):
        c = record[i]
        i += 1
        if 1 <= c <= 8:  # that many bytes as they are
            out += record[i : i + c]
            i += c
        elif c < 0x80:
            out.append(c)
        elif c >= 0xC0:  # a space and a character
            out += bytes((32, c ^ 0x80))
        else:  # repeat something from before
            pair = (c << 8 | record[i]) & 0x3FFF
            i += 1
            for _ in range((pair & 7) + 3):
                out.append(out[-(pair >> 3)])
    return bytes(out)


def plain_text(path: Path, ext: str, work_dir: Path) -> str | None:
    """Words of a book, or None when we cannot read this format here."""
    try:
        if ext == "epub":
            return _epub_text(path)
        if ext == "docx":
            return officetext.source_text(path, "docx")
        if ext == "txt":
            return decode_text(path)[0]
        if ext == "fb2":
            return _fb2_text(path)
        if ext == "pdf":
            with mupdf.open_doc(path) as doc:
                return " ".join(mupdf.page_texts(path, list(range(doc.page_count))))
        if ext == "htmlz":
            with zipfile.ZipFile(path) as zf:
                return html_text(zf.read("index.html")[:MAX_ENTRY_BYTES].decode("utf-8"))
        if ext in ("mobi", "azw3", "azw", "lit", "lrf", "pdb", "rtf"):
            as_text = calibre.convert(path, ext, "txt", work_dir / "text", reading_args(path, ext))
            return decode_text(as_text)[0]
    except Exception:  # unreadable here does not mean the conversion failed
        return None
    return None


def html_text(raw: str) -> str:
    return html.unescape(_TAGS.sub(" ", _MARKUP.sub(" ", raw)))


def markdown_text(raw: str) -> str:
    """Words of a Markdown file: without the YAML header and without link and picture targets."""
    body = re.sub(r"\A---\n.*?\n(---|\.\.\.)\n", "", raw.replace("\r\n", "\n"), flags=re.S)
    return re.sub(r"\]\([^)]*\)", "]", body)


def docx_title(path: Path) -> str:
    """Title in a Word file's properties (Pandoc ignores it), or ''."""
    try:
        with zipfile.ZipFile(path) as zf:
            root = ElementTree.fromstring(zf.read("docProps/core.xml"))  # noqa: S314
    except (OSError, KeyError, zipfile.BadZipFile, ElementTree.ParseError):
        return ""
    node = root.find("{http://purl.org/dc/elements/1.1/}title")
    return (node.text or "").strip() if node is not None else ""


def compare_words(source: str | None, produced: str | None, report: FidelityReport) -> None:
    """Add the share of the source's words that the result lacks to `report`."""
    if source is None or produced is None:
        report.warnings.append("The words of the result could not be compared with the original.")
        return
    loss, examples = officetext.missing_ratio(source, produced)
    report.details["words_missing"] = round(loss, 4)
    if loss > MAX_WORD_LOSS:
        report.warnings.append(
            f"{loss:.0%} of the words of the original are missing from the result "
            f"(e.g. {', '.join(examples)})."
        )
        report.ok = False


def same_title(a: str, b: str) -> bool:
    def norm(text: str) -> str:
        return re.sub(r"\W+", " ", unicodedata.normalize("NFC", text).lower()).strip()

    return norm(a) == norm(b)
