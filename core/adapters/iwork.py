"""What is inside Pages, Numbers and Keynote files, to check a conversion against the source.

Files up to iWork '09 hold one XML document, and often a PDF that the program itself has saved.
Newer files hold IWA archives: Protocol Buffers messages, compressed with Snappy (without its
usual frame). Only the few fields needed here are read.
"""

from __future__ import annotations

import gzip
import io
import re
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from lxml import etree

_MAX_BYTES = 100_000_000
_STORAGE, _TABLE_TEXTS, _CHART = 2001, 6005, 5021  # message types


@dataclass
class Contents:
    text: str = ""
    charts: int = 0
    pdf: bytes | None = None  # saved by the program when the file was closed


def inspect(path: Path) -> Contents | None:
    """None if the file cannot be read this way; that says nothing about the conversion."""
    try:
        with zipfile.ZipFile(path) as package:
            if sum(i.file_size for i in package.infolist()) > 20 * _MAX_BYTES:
                return None
            names = package.namelist()
            inner = next((n for n in names if n.endswith("Index.zip")), None)
            found = Contents()
            pdf = next((n for n in names if n.endswith("QuickLook/Preview.pdf")), None)
            if pdf:
                found.pdf = package.read(pdf)
            if inner:
                with zipfile.ZipFile(io.BytesIO(package.read(inner))) as index:
                    _read_iwa(index, found)
            elif any(n.endswith(".iwa") for n in names):
                _read_iwa(package, found)
            else:
                _read_xml(package, found)
            return found
    except (zipfile.BadZipFile, OSError, ValueError, IndexError, KeyError, RuntimeError,
            StopIteration,
            EOFError, etree.XMLSyntaxError):  # fmt: skip
        return None


def locked(path: Path) -> bool:
    """Protected with a password: a hint next to the archives, or a part no zip program can open."""
    try:
        with zipfile.ZipFile(path) as package:
            names = package.namelist()
            if any(n.endswith((".iwph", ".iwpv2")) for n in names):
                return True
            for name in ("index.xml", "index.apxl"):
                if name in names:
                    with package.open(name) as file:
                        return not file.read(5).startswith(b"<")
        return False
    except (NotImplementedError, RuntimeError):  # an own way of packing, or an encrypted entry
        return True
    except (zipfile.BadZipFile, OSError):
        return False


# --- up to iWork '09 --------------------------------------------------------------------------------
def _read_xml(package: zipfile.ZipFile, found: Contents) -> None:
    name = next(
        n for n in package.namelist()
        if re.fullmatch(r"(.+/)?(index\.xml|(index|presentation)\.apxl)(\.gz)?", n)
    )  # fmt: skip
    data = package.read(name)
    if name.endswith(".gz"):
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as packed:
            data = packed.read(_MAX_BYTES)
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)
    root = etree.fromstring(data, parser)
    parts: list[str] = []
    skip = ("{*}theme-list", "{*}stylesheet", "{*}metadata", "{*}section-prototypes")
    for name in skip:
        for node in list(root.iter(name)):
            if node.getparent() is not None:
                node.getparent().remove(node)
    for node in root.iter("{*}p"):
        parts.append(" ".join(node.itertext()))
    for node in root.iter("{*}ct"):  # cells of a table
        parts += [v for k, v in node.attrib.items() if k.endswith("}s")]
    found.text = "\n".join(parts)
    found.charts = sum(1 for tag in ("chart-info", "chart") for _ in root.iter(f"{{*}}{tag}"))


# --- since 2013 -------------------------------------------------------------------------------------
def _read_iwa(package: zipfile.ZipFile, found: Contents) -> None:
    parts: list[str] = []
    for name in package.namelist():
        if not name.endswith(".iwa") or re.search(r"/(Master|Template)Slide", name):
            continue
        for kind, body in _messages(_unpack(package.read(name))):
            if kind == _CHART:
                found.charts += 1
            elif kind == _STORAGE:
                parts += [
                    v.decode("utf-8", "replace")
                    for n, v in _fields(body)
                    if n == 3 and isinstance(v, bytes)
                ]
            elif kind == _TABLE_TEXTS:
                for number, entry in _fields(body):
                    if number == 3 and isinstance(entry, bytes):
                        parts += [
                            v.decode("utf-8", "replace")
                            for n, v in _fields(entry) if n == 3 and isinstance(v, bytes)
                        ]  # fmt: skip
    found.text = "\n".join(parts)


def _unpack(data: bytes) -> bytes:
    out = bytearray()
    at = 0
    while at + 4 <= len(data):
        if data[at] != 0:
            raise ValueError("not an IWA chunk")
        size = int.from_bytes(data[at + 1 : at + 4], "little")
        _snappy(data[at + 4 : at + 4 + size], out)
        at += 4 + size
        if len(out) > _MAX_BYTES:
            raise ValueError("too large")
    return bytes(out)


def _snappy(data: bytes, out: bytearray) -> None:
    start = len(out)
    _, at = _varint(data, 0)
    while at < len(data):
        tag = data[at]
        at += 1
        if tag & 3 == 0:  # the bytes themselves
            size = tag >> 2
            if size >= 60:
                extra = size - 59
                size = int.from_bytes(data[at : at + extra], "little")
                at += extra
            out += data[at : at + size + 1]
            at += size + 1
            continue
        if tag & 3 == 1:  # a repetition of what came before
            size, offset = ((tag >> 2) & 7) + 4, ((tag >> 5) << 8) | data[at]
            at += 1
        else:
            width = 2 if tag & 3 == 2 else 4
            size, offset = (tag >> 2) + 1, int.from_bytes(data[at : at + width], "little")
            at += width
        if offset == 0 or offset > len(out) - start:
            raise ValueError("damaged")
        for _ in range(size):
            out.append(out[-offset])


def _varint(data: bytes, at: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        byte = data[at]
        at += 1
        value |= (byte & 0x7F) << shift
        shift += 7
        if byte < 0x80:
            return value, at
        if shift > 63:
            raise ValueError("damaged")


def _fields(data: bytes) -> Iterator[tuple[int, int | bytes]]:
    """(field number, value) of a Protocol Buffers message."""
    at = 0
    while at < len(data):
        key, at = _varint(data, at)
        kind = key & 7
        value: int | bytes
        if kind == 0:
            value, at = _varint(data, at)
        elif kind in (1, 5):
            size = 8 if kind == 1 else 4
            value, at = data[at : at + size], at + size
        elif kind == 2:
            size, at = _varint(data, at)
            if at + size > len(data):
                raise ValueError("damaged")
            value, at = data[at : at + size], at + size
        else:
            raise ValueError("damaged")
        yield key >> 3, value


def _messages(data: bytes) -> Iterator[tuple[int, bytes]]:
    at = 0
    while at < len(data):
        size, at = _varint(data, at)
        header, at = data[at : at + size], at + size
        for number, info in _fields(header):
            if number == 2 and isinstance(info, bytes):
                facts = {n: v for n, v in _fields(info) if isinstance(v, int)}
                length = facts.get(3, 0)
                yield facts.get(1, 0), data[at : at + length]
                at += length
