"""Windows pictures (EMF, WMF): their size, and a page of exactly that size around them."""

from __future__ import annotations

import base64
import gzip
import math
import struct
import zlib
from pathlib import Path

from core.errors import OperationFailed

_MAX_BYTES = 200_000_000
_MM = (0.5, 3000.0)  # sizes that are believed

# LibreOffice only accepts the page size when the document has a section with styles.
_PAGE = """<?xml version="1.0" encoding="UTF-8"?>
<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" \
xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" \
xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" \
xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" \
xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" office:version="1.3" \
office:mimetype="application/vnd.oasis.opendocument.graphics">
<office:styles><style:style style:name="standard" style:family="graphic"/></office:styles>
<office:automatic-styles>
<style:page-layout style:name="P"><style:page-layout-properties fo:margin-top="0mm" \
fo:margin-bottom="0mm" fo:margin-left="0mm" fo:margin-right="0mm" fo:page-width="{width}mm" \
fo:page-height="{height}mm" style:print-orientation="{turned}"/></style:page-layout>
<style:style style:name="D" style:family="drawing-page"/>
<style:style style:name="G" style:family="graphic" style:parent-style-name="standard">\
<style:graphic-properties draw:stroke="none" draw:fill="none"/></style:style>
</office:automatic-styles>
<office:master-styles><style:master-page style:name="M" style:page-layout-name="P" \
draw:style-name="D"/></office:master-styles>
<office:body><office:drawing><draw:page draw:name="page1" draw:style-name="D" \
draw:master-page-name="M"><draw:frame draw:style-name="G" svg:x="0mm" svg:y="0mm" \
svg:width="{width}mm" svg:height="{height}mm"><draw:image><office:binary-data>{data}\
</office:binary-data></draw:image></draw:frame></draw:page></office:drawing></office:body>
</office:document>
"""


def unpack(src: Path, out: Path) -> Path:
    """EMZ, WMZ and SVGZ are the same pictures, compressed."""
    try:
        with gzip.open(src) as packed:
            data = packed.read(_MAX_BYTES + 1)
    except (OSError, EOFError, zlib.error) as exc:
        raise OperationFailed("This file is damaged.") from exc
    if len(data) > _MAX_BYTES:
        raise OperationFailed("This file is too large when unpacked.")
    out.write_bytes(data)
    return out


def size_mm(data: bytes) -> tuple[float, float] | None:
    """The size the picture itself states, if it is a sensible one."""
    try:
        if data[:4] == b"\xd7\xcd\xc6\x9a":
            left, top, right, bottom, inch = struct.unpack_from("<4hH", data, 6)
            size = (abs(right - left) / inch * 25.4, abs(bottom - top) / inch * 25.4)
        elif data[40:44] == b" EMF":
            left, top, right, bottom = struct.unpack_from("<4i", data, 24)
            size = ((right - left) / 100, (bottom - top) / 100)
        else:  # the oldest kind of WMF does not say
            return None
    except (struct.error, ZeroDivisionError):
        return None
    return size if all(math.isfinite(v) and _MM[0] <= v <= _MM[1] for v in size) else None


def page_around(src: Path, out: Path) -> bool:
    """Write a drawing whose only page is as large as the picture. False: the size is unknown."""
    data = src.read_bytes()
    size = size_mm(data)
    if size is None:
        return False
    out.write_text(
        _PAGE.format(
            width=round(size[0], 3), height=round(size[1], 3),
            turned="landscape" if size[0] > size[1] else "portrait",
            data=base64.b64encode(data).decode("ascii"),
        ),
        encoding="utf-8",
    )  # fmt: skip
    return True
