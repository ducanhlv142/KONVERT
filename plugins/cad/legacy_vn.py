"""Convert text written in old Vietnamese CAD fonts (TCVN3, VNI-Windows) to Unicode.

Old drawings store Vietnamese as single-byte codes that only make sense with the matching font
(.VnArial, VNI-Times ...). ezdxf has already decoded those bytes with the drawing's code page, so
this module encodes each character back to its byte and reads it with the table of the font.

What is converted: TEXT, MTEXT, ATTRIB and ATTDEF whose text style uses such a font, and the parts
of an MTEXT that choose such a font themselves (\\f codes). A text that already holds real Vietnamese
letters, or letters the code page cannot map back, is left as it is and counted, so the report can
say so.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from plugins.cad.legacy_vn_tables import TCVN3, VNI

UNICODE_FONT = "arial.ttf"
UNICODE_NAME = "Arial"
_TYPES = ("TEXT", "MTEXT", "ATTRIB", "ATTDEF")
_LONGEST_VNI = max(len(k) for k in VNI)
# MTEXT formatting: codes with an argument, \U+XXXX, one-letter codes and escapes, groups.
_MTEXT_CODE = re.compile(
    r"\\[ACHQTWacfFhpqtwS][^;]*;|\\U\+[0-9A-Fa-f]{4}|\\.|[{}]|%%[A-Za-z]", re.DOTALL
)
_MTEXT_FONT = re.compile(r"\\[fF]([^;|]*)")


@dataclass
class Conversion:
    converted: int = 0
    kept: int = 0  # texts in an old font that could not be converted
    capitals_by_name: bool = False  # a "...H" font was read as capitals from its name


def font_kind(font: str) -> str | None:
    """Encoding of a font file name: tcvn3, tcvn3-caps, vni, or None for other fonts."""
    name = font.strip().lower()
    stem = name.rsplit(".", 1)[0] if name.endswith((".ttf", ".shx", ".otf")) else name
    if name.startswith(".vn"):
        return "tcvn3-caps" if stem.endswith("h") else "tcvn3"
    if name.startswith(("vni-", "vni_")):
        return "vni"
    return None


def _tcvn3(text: str, encoding: str, capitals: bool) -> str | None:
    out: list[str] = []
    for ch in text:
        try:
            raw = ch.encode(encoding)
        except UnicodeEncodeError:
            return None  # real Unicode letters or something we cannot map back
        if len(raw) == 1 and raw[0] >= 0x80:
            reading = TCVN3.get(raw[0])
            out.append(reading[1 if capitals else 0] if reading else ch)
        else:
            out.append(ch.upper() if capitals else ch)  # a capitals font draws every letter big
    return "".join(out)


def _vni(text: str, encoding: str) -> str | None:
    try:
        text.encode(encoding)
    except UnicodeEncodeError:
        return None
    out: list[str] = []
    i = 0
    while i < len(text):
        for size in range(min(_LONGEST_VNI, len(text) - i), 0, -1):
            piece = text[i : i + size]
            if piece in VNI and (size > 1 or ord(piece) >= 0x80):
                out.append(VNI[piece])
                i += size
                break
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def _run(text: str, mode: str | None, encoding: str) -> str | None:
    if mode is None:
        return text
    if mode == "vni":
        return _vni(text, encoding)
    return _tcvn3(text, encoding, mode == "tcvn3-caps")


def _mtext(text: str, mode: str | None, encoding: str) -> tuple[str, bool, set[str]]:
    """New content, whether some part had to stay as it was, and the encodings that were read."""
    out: list[str] = []
    failed = False
    used: set[str] = set()
    outer: list[str | None] = []

    def add(piece: str) -> None:
        nonlocal failed
        new = _run(piece, mode, encoding)
        failed = failed or new is None
        if mode and new is not None and new != piece:
            used.add(mode)
        out.append(piece if new is None else new)

    at = 0
    for code in _MTEXT_CODE.finditer(text):
        add(text[at : code.start()])
        at = code.end()
        part = code[0]
        if part == "{":
            outer.append(mode)
        elif part == "}":
            mode = outer.pop() if outer else mode
        elif font := _MTEXT_FONT.match(part):
            mode = font_kind(font[1])
            if mode:
                part = part[: font.start(1)] + UNICODE_NAME + part[font.end(1) :]
        elif part.startswith("\\S"):  # a stacked fraction is text too
            out.append(part[:2])
            add(part[2:-1])
            part = ";"
        out.append(part)
    add(text[at:])
    return "".join(out), failed, used


def convert_document(doc: Any) -> Conversion:
    """Rewrite old-font texts of `doc` in place and give those styles a Unicode font."""
    # Files from R2007 on are UTF-8, but old fonts still mean the Windows Latin code points.
    encoding = doc.encoding or "cp1252"
    if encoding.lower().replace("-", "") == "utf8":
        encoding = "cp1252"
    result = Conversion()
    modes = {s.dxf.name.lower(): font_kind(s.dxf.font or "") for s in doc.styles}
    for entity in list(doc.entitydb.values()):
        kind = entity.dxftype()
        if kind not in _TYPES:
            continue
        mode = modes.get(entity.dxf.get("style", "Standard").lower())
        if kind == "MTEXT":
            text = entity.text
            new, failed, used = _mtext(text, mode, encoding)
            entity.text = new
        else:
            text = entity.dxf.get("text", "")
            read = _run(text, mode, encoding)
            failed = read is None
            used = {mode} if mode and read is not None and read != text else set()
            entity.dxf.text = text if read is None else read
        result.kept += failed
        result.converted += bool(used)
        result.capitals_by_name = result.capitals_by_name or "tcvn3-caps" in used
    # The old fonts are rarely installed, so any text in them is better drawn with a Unicode font.
    for style in doc.styles:
        if modes.get(style.dxf.name.lower()):
            style.dxf.font = UNICODE_FONT
            style.dxf.bigfont = ""
    return result
