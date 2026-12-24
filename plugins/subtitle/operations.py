"""Subtitles: change the format, repair the encoding, move or stretch the times."""

from __future__ import annotations

import re
from pathlib import Path
from typing import ClassVar, Literal

from pydantic import BaseModel, Field

from core.errors import ValidationFailed
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation
from core.textfiles import read_text
from plugins.subtitle import formats
from plugins.subtitle.formats import Cue, Subtitles

TYPES = ["application/x-subrip", "text/vtt", "text/x-ssa"]
_SPEED = {
    "keep": 1.0,
    "23.976 to 25": 24000 / 1001 / 25,
    "25 to 23.976": 25 / (24000 / 1001),
    "24 to 25": 24 / 25,
    "25 to 24": 25 / 24,
}


class ConvertParams(BaseModel):
    target: Literal["srt", "vtt", "ass", "txt"] = Field(
        "srt", title="Convert to", description="txt = only the words, without times."
    )
    shift: float = Field(
        0, ge=-36000, le=36000, title="Move all times (seconds)",
        description="1.5 = later, -1.5 = earlier.",
    )  # fmt: skip
    frame_rate: Literal["keep", "23.976 to 25", "25 to 23.976", "24 to 25", "25 to 24"] = Field(
        "keep",
        title="Frame rate",
        description="For subtitles that drift further and further away from the film.",
    )


def _load(path: Path) -> tuple[Subtitles, str, str]:
    """(subtitles, format, encoding); the content decides, not the file name."""
    text, encoding = read_text(path, 20_000_000)
    head = text.lstrip("\ufeff \n")
    if head.startswith("WEBVTT"):
        kind = "vtt"
    elif "[events]" in head.lower():
        kind = "ass"
    else:
        kind = "srt"
    found = formats.READERS[kind](text)
    if not found.cues:
        raise ValidationFailed(f"No subtitles were found in “{path.name}”.")
    return found, kind, encoding


def _retime(cues: list[Cue], p: ConvertParams) -> list[Cue]:
    factor, shift = _SPEED[p.frame_rate], round(p.shift * 1000)
    moved = [
        Cue(round(c.start * factor) + shift, round(c.end * factor) + shift, c.text) for c in cues
    ]
    return [Cue(max(0, c.start), c.end, c.text) for c in moved if c.end > 0]


@register_operation
class Convert(BaseOperation):
    id: ClassVar[str] = "subtitle.convert"
    title: ClassVar[str] = "Convert or re-time subtitles"
    title_vi: ClassVar[str] = "Chuyển định dạng / chỉnh giờ phụ đề"
    group: ClassVar[str] = "subtitle"
    input_types: ClassVar[list[str]] = TYPES
    output_types: ClassVar[list[str]] = [*TYPES, "text/plain"]
    params_schema: ClassVar[type[BaseModel]] = ConvertParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = ConvertParams.model_validate(params)
        found, kind, _ = _load(inputs[0])
        out = ctx.output_dir / f"{inputs[0].stem or 'subtitles'}.{p.target}"
        cues = _retime(found.cues, p)
        if not cues:
            raise ValidationFailed("Moved by that much, no subtitle is left.")
        if kind == p.target == "ass":  # only the times change, so every style stays
            text = _retime_ass(read_text(inputs[0])[0], p)
        else:
            text = formats.WRITERS[p.target](cues)
        out.write_text(text, encoding="utf-8", newline="\n")
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        p = ConvertParams.model_validate(params)
        source, kind, encoding = _load(inputs[0])
        want = _retime(source.cues, p)
        report = FidelityReport(details={"subtitles": len(want), "encoding": encoding})
        lost = len(source.cues) - len(want)
        if lost:
            report.warnings.append(
                f"{lost} subtitles would start before the film and were left out."
            )
        if source.dropped_styles and kind != p.target:
            report.warnings.append(
                f"Colours, positions or effects of {source.dropped_styles} subtitles were dropped."
            )
        if p.target == "txt":
            got_text = outputs[0].read_text(encoding="utf-8").split()
            same = got_text == " ".join(formats.plain(c.text) for c in want).split()
        else:
            got = _load(outputs[0])[0].cues
            step = 10 if p.target == "ass" else 1  # ASS counts in hundredths of a second
            same = len(got) == len([c for c in want if c.end > 0]) and all(
                abs(a.start - b.start) <= step
                and abs(a.end - b.end) <= step
                and _words(a.text) == _words(b.text)
                for a, b in zip(want, got, strict=False)
            )
        if not same:
            report.warnings.append("Some words or times differ from the original.")
        report.ok = not report.warnings
        return report


def _words(text: str) -> list[str]:
    return formats.plain(text).replace("{", "(").replace("}", ")").split()


def _retime_ass(text: str, p: ConvertParams) -> str:
    factor, shift = _SPEED[p.frame_rate], round(p.shift * 1000)

    def line(match: re.Match[str]) -> str:
        times = []
        for h, m, s, f in re.findall(r"(\d+):(\d{1,2}):(\d{1,2})[.:](\d{1,3})", match[2]):
            ms = ((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int(f.ljust(3, "0"))
            times.append(round(ms * factor) + shift)
        if times[1] <= 0:
            return ""
        return f"{match[1]}{formats.ass_clock(max(0, times[0]))},{formats.ass_clock(times[1])}{match[3]}"

    time = r"\d+:\d{1,2}:\d{1,2}[.:]\d{1,3}"
    return re.sub(rf"(?m)^(Dialogue:[^,]*,)({time}\s*,\s*{time})(.*\n?)", line, text)
