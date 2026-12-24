"""Convert fonts between desktop files (TTF, OTF, TTC) and web fonts (WOFF, WOFF2)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, ClassVar, Literal

from fontTools import subset
from fontTools.ttLib import TTCollection, TTFont, TTLibError
from pydantic import BaseModel, Field

from core.errors import OperationFailed, ValidationFailed
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation

INPUTS = ["font/ttf", "font/otf", "font/woff", "font/woff2", "font/collection"]
MAX_BYTES = 100_000_000
# Latin with all Vietnamese letters, combining accents, punctuation, đ and the đồng sign.
VIETNAMESE = [
    (0x0020, 0x007E), (0x00A0, 0x024F), (0x0300, 0x036F), (0x1E00, 0x1EFF), (0x2000, 0x206F),
    (0x20A0, 0x20BF), (0x2100, 0x214F), (0x2190, 0x2193), (0x2200, 0x22FF),
]  # fmt: skip


class ConvertParams(BaseModel):
    target: Literal["woff2", "woff", "desktop"] = Field(
        "woff2",
        title="Convert to",
        description="woff2 / woff = for websites; desktop = TTF or OTF, whichever is inside.",
    )
    letters: Literal["all", "latin + vietnamese"] = Field(
        "all",
        title="Letters to keep",
        description="Fewer letters make a web font much smaller.",
    )


def _open(path: Path) -> list[TTFont]:
    if path.stat().st_size > MAX_BYTES:
        raise ValidationFailed("This font file is too large.")
    try:
        with path.open("rb") as fh:
            if fh.read(4) == b"ttcf":
                return list(TTCollection(str(path)).fonts)
        font = TTFont(str(path))
        font.getGlyphOrder()
        return [font]
    except ImportError as exc:  # the Brotli package
        raise OperationFailed("WOFF2 is not available on this server.") from exc
    except (TTLibError, OSError, ValueError, KeyError, AssertionError) as exc:
        raise OperationFailed("This file is not a readable font.") from exc


def _extension(font: TTFont, target: str) -> str:
    if target != "desktop":
        return target
    return "otf" if "CFF " in font or "CFF2" in font else "ttf"


def _codes(font: TTFont) -> set[int]:
    return set(font.getBestCmap() or {})


def _wanted(font: TTFont, letters: str) -> set[int]:
    codes = _codes(font)
    if letters == "all":
        return codes
    return {c for c in codes if any(a <= c <= b for a, b in VIETNAMESE)}


def _name(font: TTFont) -> str:
    try:
        name = font["name"].getDebugName(6) or font["name"].getDebugName(4) or ""
    except (KeyError, TTLibError, UnicodeDecodeError):
        return ""
    return re.sub(r"[^\w.-]", "_", name)[:80]


@register_operation
class Convert(BaseOperation):
    id: ClassVar[str] = "font.convert"
    title: ClassVar[str] = "Convert a font (TTF, OTF, WOFF, WOFF2)"
    title_vi: ClassVar[str] = "Chuyển định dạng phông chữ (TTF, OTF, WOFF, WOFF2)"
    group: ClassVar[str] = "font"
    input_types: ClassVar[list[str]] = INPUTS
    output_types: ClassVar[list[str]] = INPUTS[:4]
    params_schema: ClassVar[type[BaseModel]] = ConvertParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = ConvertParams.model_validate(params)
        fonts = _open(inputs[0])
        outputs = []
        for number, font in enumerate(fonts, 1):
            stem = inputs[0].stem or "font"
            if len(fonts) > 1:
                stem = _name(font) or f"{stem}_{number}"
            if p.letters != "all":
                _reduce(font, _wanted(font, p.letters))
            out = ctx.output_dir / f"{stem}.{_extension(font, p.target)}"
            font.flavor = None if p.target == "desktop" else p.target
            try:
                font.save(str(out), reorderTables=None)
            except ImportError as exc:
                raise OperationFailed("WOFF2 is not available on this server.") from exc
            outputs.append(out)
            ctx.progress(number / len(fonts), f"Font {number}/{len(fonts)}")
        return outputs

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        """Same letters, and for every one of them the same width and outline."""
        p = ConvertParams.model_validate(params)
        report = FidelityReport()
        for source, path in zip(_open(inputs[0]), outputs, strict=True):
            made = _open(path)[0]
            wanted = _wanted(source, p.letters)
            if _codes(made) != wanted:
                report.warnings.append(f"{path.name}: some letters are missing.")
            elif changed := changed_glyphs(source, made, wanted):
                report.warnings.append(f"{path.name}: {changed} letters look different.")
            try:
                rights = int(source["OS/2"].fsType)
            except (KeyError, TTLibError, AttributeError):
                rights = 0
            if p.target != "desktop" and rights & 0x0002:
                report.warnings.append(
                    f"{path.name}: the maker of this font does not allow embedding it."
                )
            report.details[path.name] = {"letters": len(wanted), "bytes": path.stat().st_size}
        report.ok = not report.warnings
        return report


def _reduce(font: TTFont, codes: set[int]) -> None:
    options = subset.Options()
    options.layout_features = ["*"]  # keep ligatures, kerning, stylistic sets
    options.name_IDs = ["*"]
    options.notdef_outline = True
    options.glyph_names = True
    cutter = subset.Subsetter(options)
    cutter.populate(unicodes=codes)
    cutter.subset(font)


def outline(font: TTFont, name: str) -> list[Any]:
    from fontTools.pens.recordingPen import DecomposingRecordingPen

    glyphs = font.getGlyphSet()
    pen = DecomposingRecordingPen(glyphs)
    glyphs[name].draw(pen)
    return [glyphs[name].width, *pen.value]


def changed_glyphs(a: TTFont, b: TTFont, codes: set[int]) -> int:
    """How many of (at most 2000 evenly spread) letters differ in width or outline."""
    cmap_a, cmap_b = a.getBestCmap() or {}, b.getBestCmap() or {}
    chosen = sorted(codes)[:: max(1, len(codes) // 2000)]
    return sum(outline(a, cmap_a[c]) != outline(b, cmap_b[c]) for c in chosen)
