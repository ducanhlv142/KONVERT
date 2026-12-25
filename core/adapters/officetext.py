"""Read the visible text of Office files, to check that a conversion did not lose or mangle words."""

from __future__ import annotations

import io
import re
import unicodedata
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any


def words(text: str) -> set[str]:
    """Lower-cased NFC word set (single characters ignored: too noisy)."""
    norm = unicodedata.normalize("NFC", text).lower()
    return {w for w in re.findall(r"\w+", norm) if len(w) > 1 and not w.isdigit()}


def source_text(path: Path, ext: str) -> str | None:
    """Text of a DOCX/XLSX/PPTX source, or None for formats we cannot read cheaply."""
    try:
        if ext == "docx":
            return _docx(path)
        if ext == "xlsx":
            return _xlsx(path)
        if ext == "pptx":
            return _pptx(path)
    except Exception:  # unreadable here does not mean the conversion failed
        return None
    return None


def _as_document(path: Path) -> io.BytesIO:
    """Files with macros and templates (docm, dotx, pptm, potx…) differ from documents only in the
    declared type of their main part, but the libraries refuse them for it."""
    out = io.BytesIO()
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            data = src.read(info)
            if info.filename == "[Content_Types].xml":
                data = re.sub(
                    rb"application/vnd\.ms-(word|powerpoint)\.(document|template|presentation|slideshow)"
                    rb"\.macroEnabled(\.main|Template\.main)\+xml",
                    lambda m: _MAIN[m[1]],
                    data,
                )
                data = re.sub(rb"(wordprocessingml)\.template\.main", rb"\1.document.main", data)
                data = re.sub(
                    rb"(presentationml)\.(template|slideshow)\.main", rb"\1.presentation.main", data
                )
            dst.writestr(info, data)
    return out


_OPEN = b"application/vnd.openxmlformats-officedocument."
_MAIN = {
    b"word": _OPEN + b"wordprocessingml.document.main+xml",
    b"powerpoint": _OPEN + b"presentationml.presentation.main+xml",
}


def _docx(path: Path) -> str:
    import docx

    doc = docx.Document(_as_document(path))
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        parts += [cell.text for row in table.rows for cell in row.cells]
    return "\n".join(parts)


def _xlsx(path: Path) -> str:
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        return "\n".join(
            v
            for ws in wb.worksheets
            for row in ws.iter_rows(values_only=True)
            for v in row
            if isinstance(v, str)
        )
    finally:
        wb.close()


def _pptx(path: Path) -> str:
    from pptx import Presentation

    parts: list[str] = []
    for slide in Presentation(_as_document(path)).slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                parts.append(shape.text_frame.text)
            if getattr(shape, "has_table", False) and shape.has_table:
                parts += [c.text for row in shape.table.rows for c in row.cells]
    return "\n".join(parts)


_ODF_TEXT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"


def _pieces(part: Any) -> Iterator[str]:
    """The text of an OpenDocument paragraph, where spaces, tabs and line ends can be elements."""
    if part.tag in (f"{_ODF_TEXT}s", f"{_ODF_TEXT}tab", f"{_ODF_TEXT}line-break"):
        yield " "
    yield part.text or ""
    for child in part.iterchildren("*"):
        yield from _pieces(child)
        yield child.tail or ""


def every_text(path: Path) -> str | None:
    """All text of a DOCX/XLSX/PPTX or ODT/ODS/ODP: also text boxes, headers, notes and shapes on a
    sheet. None for files that are neither."""
    from lxml import etree

    wanted = re.compile(
        r"word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml|xl/sharedStrings\.xml"
        r"|xl/drawings/drawing\d+\.xml|xl/worksheets/sheet\d+\.xml"
        r"|ppt/(slides|notesSlides)/\w+\.xml"
    )
    open_document = ("content.xml", "styles.xml")  # headers and footers are among the styles
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=True)
    parts: list[str] = []
    try:
        with zipfile.ZipFile(path) as package:
            names = package.namelist()
            if "content.xml" in names:
                for name in set(open_document) & set(names):
                    root = etree.fromstring(package.read(name), parser)
                    parts += [
                        "".join(_pieces(p)) for p in root.iter(f"{_ODF_TEXT}p", f"{_ODF_TEXT}h")
                    ]
                return "\n".join(parts)
            names = [n for n in names if wanted.fullmatch(n)]
            if not names:
                return None
            for name in names:
                for block in etree.fromstring(package.read(name), parser).iter("{*}p", "{*}si"):
                    parts.append("".join(t.text or "" for t in block.iter("{*}t")))
    except (zipfile.BadZipFile, etree.XMLSyntaxError, KeyError):
        return None
    return "\n".join(parts)


def missing_ratio(expected: str, produced: str) -> tuple[float, list[str]]:
    """Share of expected words absent from `produced`, plus a few examples."""
    want, got = words(expected), words(produced)
    if not want:
        return 0.0, []
    missing = sorted(want - got)
    return len(missing) / len(want), missing[:5]
