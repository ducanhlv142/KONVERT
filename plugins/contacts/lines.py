"""The line format that contact (vCard) and calendar (iCalendar) files have in common."""

from __future__ import annotations

import base64
import binascii
import quopri
import re
from collections.abc import Iterator
from dataclasses import dataclass, field

_NAME = re.compile(r"(?:([\w-]+)\.)?([\w-]+)((?:;[^:;\"]*(?:\"[^\"]*\"[^:;\"]*)*)*):(.*)", re.S)
_PARAM = re.compile(r";([^=;:]+)(?:=((?:\"[^\"]*\"|[^;\"])*))?")


@dataclass
class Line:
    name: str
    value: str
    params: dict[str, list[str]] = field(default_factory=dict)
    group: str = ""

    def types(self) -> set[str]:
        """What a phone number or address is for: TYPE=cell,home or, in old files, ;CELL;HOME."""
        return {t.lower() for t in self.params.get("TYPE", [])}


def parse(text: str) -> Iterator[Line]:
    """Every property, with long lines joined and the encodings of old files undone."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    rows = iter(re.sub(r"\n[ \t]", "", _join_quoted(text)).split("\n"))
    for row in rows:
        found = _NAME.fullmatch(row)
        if found is None:
            continue
        line = Line(found[2].upper(), found[4], group=(found[1] or "").lower())
        for key, value in _PARAM.findall(found[3]):
            if value:
                line.params.setdefault(key.strip().upper(), []).extend(
                    v.strip().strip('"') for v in re.findall(r'"[^"]*"|[^,]+', value)
                )
            elif key.strip().upper() in ("QUOTED-PRINTABLE", "BASE64"):
                line.params["ENCODING"] = [key.strip()]
            else:  # version 2.1 writes TEL;CELL: for TEL;TYPE=CELL:
                line.params.setdefault("TYPE", []).append(key.strip())
        if "QUOTED-PRINTABLE" in _encoding(line):
            charset = line.params.get("CHARSET", ["utf-8"])[0]
            line.value = _decode(quopri.decodestring(line.value.encode("utf-8")), charset)
        yield line


def _encoding(line: Line) -> set[str]:
    return {e.upper() for e in line.params.get("ENCODING", [])}


def _join_quoted(text: str) -> str:
    """Quoted-printable values go on after a "=" at the end of the line, without a space."""
    out: list[str] = []
    open_value = False
    for row in text.split("\n"):
        if open_value:
            out[-1] = out[-1][:-1] + row
        else:
            out.append(row)
        head = out[-1].split(":", 1)[0].upper()
        open_value = "QUOTED-PRINTABLE" in head and out[-1].endswith("=")
    return "\n".join(out)


def _decode(raw: bytes, charset: str) -> str:
    for name in (charset, "utf-8", "cp1258"):
        try:
            return raw.decode(name)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", "replace")


def binary(line: Line) -> bytes | None:
    """A picture inside the file, if `line` holds one."""
    value = line.value
    if value.startswith("data:") and ";base64," in value:
        value = value.split(";base64,", 1)[1]
    elif not _encoding(line) & {"B", "BASE64"}:
        return None
    try:
        return base64.b64decode(re.sub(r"\s", "", value), validate=True)
    except (binascii.Error, ValueError):
        return None


def split(value: str, mark: str) -> list[str]:
    """Parts between unescaped `mark`s, still escaped."""
    parts, i = [""], 0
    while i < len(value):
        if value[i] == mark:
            parts.append("")
            i += 1
            continue
        step = 2 if value[i] == "\\" else 1
        parts[-1] += value[i : i + step]
        i += step
    return parts


def plain(value: str) -> str:
    """The text of an escaped value."""
    return re.sub(r"\\(.)", lambda m: "\n" if m[1] in "nN" else m[1], value, flags=re.S)


def escaped(value: str) -> str:
    value = value.replace("\r\n", "\n").replace("\r", "\n").replace("\\", "\\\\")
    return value.replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")


def fold(row: str) -> str:
    """At most 75 bytes in a line, never cut inside a letter."""
    parts, size = [""], 0
    for letter in row:
        length = len(letter.encode("utf-8"))
        if size + length > (75 if len(parts) == 1 else 74):
            parts.append("")
            size = 0
        parts[-1] += letter
        size += length
    return "\r\n ".join(parts) + "\r\n"
