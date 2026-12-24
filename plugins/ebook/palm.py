"""PalmDOC books (.pdb): plain text in numbered records. Small enough to read and write ourselves;
the Calibre of some Linux distributions fails when it writes them."""

from __future__ import annotations

import struct
import time
import unicodedata
from pathlib import Path

RECORD = 4096
_TYPE = b"TEXtREAd"


def write(text: str, title: str, out: Path) -> None:
    """Uncompressed, UTF-8. The format has room for 31 plain letters of the title."""
    data = text.replace("\r\n", "\n").encode("utf-8")
    records = [data[i : i + RECORD] for i in range(0, len(data), RECORD)] or [b""]
    if len(records) > 0xFFFE:
        raise ValueError("too long for PalmDOC")
    first = struct.pack(">HHIHHI", 1, 0, len(data), len(records), RECORD, 0)
    ascii_title = unicodedata.normalize("NFD", title.replace("Đ", "D").replace("đ", "d"))
    name = ascii_title.encode("ascii", "ignore")[:31].ljust(32, b"\0")
    now = int(time.time()) + 2082844800  # Palm counts from 1904
    count = len(records) + 1
    header = name + struct.pack(">HHIIIIII", 0, 0, now, now, 0, 0, 0, 0) + _TYPE
    header += struct.pack(">IIH", 0, 0, count)
    position = len(header) + 8 * count + 2
    table = b""
    for number, record in enumerate([first, *records]):
        table += struct.pack(">II", position, number)
        position += len(record)
    out.write_bytes(b"".join([header, table, b"\0\0", first, *records]))


def beginning(data: bytes) -> bytes:
    """Text of a PalmDOC file (up to a few hundred kilobytes, enough to recognise the encoding)."""
    if data[60:68] != _TYPE:
        raise ValueError("not PalmDOC")
    (count,) = struct.unpack_from(">H", data, 76)
    starts = [struct.unpack_from(">I", data, 78 + 8 * i)[0] for i in range(count)] + [len(data)]
    compression, _, _, records = struct.unpack_from(">HHIH", data, starts[0])
    if compression not in (1, 2):
        raise ValueError("unknown compression")
    text = bytearray()
    for i in range(1, min(records, 60, count - 1) + 1):
        record = data[starts[i] : starts[i + 1]]
        text += record if compression == 1 else unpack(record)
    return bytes(text[: text.rfind(b" ") + 1])  # not in the middle of a letter


def unpack(record: bytes) -> bytes:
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
