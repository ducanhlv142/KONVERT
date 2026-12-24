"""Reading and writing SRT, WebVTT and ASS/SSA subtitles.

A cue's text keeps line breaks and the marks <b>, <i> and <u>; everything else that only one of the
formats knows (colours, positions, voices, karaoke) is dropped and counted.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field

_TIME = r"(?:(\d+):)?(\d{1,2}):(\d{1,2})[,.](\d{1,3})"
_TIMING = re.compile(rf"^\s*{_TIME}\s*-->\s*{_TIME}(.*)$")
_TAG = re.compile(r"</?([a-zA-Z0-9:.]*)[^<>]*>")
_ASS_TIME = re.compile(r"(\d+):(\d{1,2}):(\d{1,2})[.:](\d{1,3})")


@dataclass
class Cue:
    start: int  # milliseconds
    end: int
    text: str


@dataclass
class Subtitles:
    cues: list[Cue] = field(default_factory=list)
    dropped_styles: int = 0  # cues that lost colours, positions or effects


def _ms(hours: str | None, minutes: str, seconds: str, fraction: str) -> int:
    whole = (int(hours or 0) * 60 + int(minutes)) * 60 + int(seconds)
    return whole * 1000 + int(fraction.ljust(3, "0"))


def _simple_tags(text: str) -> tuple[str, bool]:
    """Keep b, i and u; remove other tags. The flag tells whether something was removed."""
    lost = False

    def one(match: re.Match[str]) -> str:
        nonlocal lost
        name = match[1].split(".")[0].lower()
        if name in ("b", "i", "u"):
            return f"</{name}>" if match[0].startswith("</") else f"<{name}>"
        lost = True
        return ""

    return _TAG.sub(one, text), lost


def read_srt(text: str) -> Subtitles:
    lines = text.split("\n")
    marks = [(i, m) for i, line in enumerate(lines) if (m := _TIMING.match(line))]
    out = Subtitles()
    for n, (at, match) in enumerate(marks):
        stop = len(lines)
        if n + 1 < len(marks):
            stop = marks[n + 1][0]
            if stop > at + 1 and lines[stop - 1].strip().isdigit():
                stop -= 1  # the number of the next cue
        body = "\n".join(lines[at + 1 : stop]).strip("\n ")
        cleaned = re.sub(r"\{\\[^}]*\}", "", body)
        cleaned, lost = _simple_tags(cleaned)
        out.dropped_styles += lost or len(cleaned) < len(re.sub(r"<[^>]*>", "", body))
        out.cues.append(Cue(_ms(*match.groups()[:4]), _ms(*match.groups()[4:8]), cleaned))
    return out


def read_vtt(text: str) -> Subtitles:
    out = Subtitles()
    for block in re.split(r"\n[ \t]*\n", text):
        lines = block.strip("\n").split("\n")
        at = next((i for i, line in enumerate(lines[:2]) if "-->" in line), None)
        match = _TIMING.match(lines[at]) if at is not None else None
        if at is None or match is None:
            continue  # header, notes, styles, regions
        body, lost = _simple_tags("\n".join(lines[at + 1 :]))
        out.dropped_styles += lost or bool(match[9].strip())
        body = html.unescape(body).replace("\u200e", "").replace("\u200f", "")
        out.cues.append(Cue(_ms(*match.groups()[:4]), _ms(*match.groups()[4:8]), body))
    return out


def _ass_text(raw: str) -> tuple[str | None, bool]:
    """Text of a Dialogue line, or None for drawings; and whether styling was lost."""
    out: list[str] = []
    open_tags: list[str] = []
    lost = False
    for part in re.split(r"(\{[^}]*\})", raw):
        if not part.startswith("{"):
            out.append(part)
            continue
        for code in re.findall(r"\\([^\\}]+)", part):
            if re.fullmatch(r"p[1-9]\d*", code):
                return None, True
            style = re.fullmatch(r"([biu])(\d+)", code)
            if style is None:
                lost = True
                continue
            name, on = style[1], style[2] != "0"
            if on and name not in open_tags:
                open_tags.append(name)
                out.append(f"<{name}>")
            elif not on and name in open_tags:
                open_tags.remove(name)
                out.append(f"</{name}>")
    out += [f"</{name}>" for name in reversed(open_tags)]
    return "".join(out).replace("\\N", "\n").replace("\\n", "\n").replace("\\h", "\u00a0"), lost


def _ass_fields(line: str, columns: list[str]) -> dict[str, str]:
    values = line.partition(":")[2].split(",", len(columns) - 1)
    return dict(zip(columns, (v.strip() for v in values), strict=False))


def read_ass(text: str) -> Subtitles:
    out = Subtitles()
    columns = ["layer", "start", "end", "style", "name", "marginl", "marginr", "marginv",
               "effect", "text"]  # fmt: skip
    in_events = False
    for line in text.split("\n"):
        if line.startswith("["):
            in_events = line.strip().lower() == "[events]"
        elif in_events and line.startswith("Format:"):
            columns = [c.strip().lower() for c in line.partition(":")[2].split(",")]
        elif in_events and line.startswith("Dialogue:"):
            row = _ass_fields(line, columns)
            start, end = (_ASS_TIME.match(row.get(k, "")) for k in ("start", "end"))
            body, lost = _ass_text(row.get("text", ""))
            out.dropped_styles += lost
            if start and end and body is not None:
                out.cues.append(Cue(_ms(*start.groups()), _ms(*end.groups()), body))
    out.cues.sort(key=lambda c: (c.start, c.end))
    return out


READERS = {"srt": read_srt, "vtt": read_vtt, "ass": read_ass, "ssa": read_ass}


def _clock(ms: int, comma: str) -> str:
    seconds, ms = divmod(ms, 1000)
    return f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}{comma}{ms:03d}"


def _no_blank_lines(text: str) -> str:
    """An empty line would end the cue."""
    return "\n".join(line for line in text.split("\n") if line.strip())


def write_srt(cues: list[Cue]) -> str:
    return "\n".join(
        f"{n}\n{_clock(c.start, ',')} --> {_clock(c.end, ',')}\n{_no_blank_lines(c.text)}\n"
        for n, c in enumerate(cues, 1)
    )


def write_vtt(cues: list[Cue]) -> str:
    def body(text: str) -> str:
        parts = re.split(r"(</?[biu]>)", _no_blank_lines(text))
        return "".join(p if re.fullmatch(r"</?[biu]>", p) else html.escape(p, False) for p in parts)

    return "WEBVTT\n\n" + "\n".join(
        f"{_clock(c.start, '.')} --> {_clock(c.end, '.')}\n{body(c.text)}\n" for c in cues
    )


_ASS_HEAD = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,64,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,3,1,2,60,60,50,163

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def ass_clock(ms: int) -> str:
    hundredths = round(ms / 10)
    seconds, hundredths = divmod(hundredths, 100)
    return f"{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}.{hundredths:02d}"


def write_ass(cues: list[Cue]) -> str:
    def body(text: str) -> str:
        text = text.replace("{", "(").replace("}", ")")  # braces would start a style command
        text = re.sub(r"<([biu])>", r"{\\\g<1>1}", text)
        text = re.sub(r"</([biu])>", r"{\\\g<1>0}", text)
        return text.replace("\n", "\\N")

    return _ASS_HEAD + "".join(
        f"Dialogue: 0,{ass_clock(c.start)},{ass_clock(c.end)},Default,,0,0,0,,{body(c.text)}\n"
        for c in cues
    )


def plain(text: str) -> str:
    return re.sub(r"</?[biu]>", "", text)


def write_txt(cues: list[Cue]) -> str:
    return "\n".join(plain(c.text).replace("\n", " ") for c in cues if c.text.strip()) + "\n"


WRITERS = {"srt": write_srt, "vtt": write_vtt, "ass": write_ass, "txt": write_txt}
