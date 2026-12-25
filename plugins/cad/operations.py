"""DWG and DXF to PDF / PNG / SVG at a chosen scale, and DWG to DXF."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import ClassVar, Literal

from pydantic import BaseModel, Field

from core.adapters import dwg
from core.config import get_settings
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation
from plugins.cad import render

DXF = "image/vnd.dxf"
DWG = "image/vnd.dwg"


def _dwg_offered() -> bool:
    """Whether to offer DWG at all.

    On one computer (apps/local.py) this very process converts, so it knows whether a reader is there.
    On a server the API runs apart from the workers and cannot know; there the image has a reader.
    """
    return not get_settings().local or dwg.reader() is not None


# Results of `run` handed to `validate_output` (same process, one after the other).
_results: dict[str, tuple[render.Rendered, dwg.Converted | None]] = {}
_readers: dict[str, dwg.Converted] = {}
_lock = threading.Lock()


class DxfParams(BaseModel):
    target: Literal["pdf", "png", "svg"] = Field("pdf", title="Convert to")
    paper: Literal["auto", "A4", "A3", "A2", "A1", "A0"] = Field(
        "A3", title="Paper size", description="auto = as large as the drawing at the chosen scale."
    )
    scale: Literal[
        "fit", "1:1", "1:2", "1:5", "1:10", "1:20", "1:25", "1:50", "1:100", "1:200", "1:500",
        "1:1000",
    ] = Field("fit", title="Scale", description="fit = fill the paper (not to scale).")  # fmt: skip
    units: Literal["auto", "mm", "cm", "m", "inch", "feet"] = Field(
        "auto", title="Drawing unit", description="auto = the unit stored in the file."
    )
    monochrome: bool = Field(False, title="Black lines only")
    convert_vietnamese_fonts: bool = Field(
        True,
        title="Convert old Vietnamese fonts",
        description="Read text in TCVN3 / VNI fonts (.VnArial, VNI-Times ...) as Unicode.",
    )
    dpi: Literal["150", "200", "300", "600"] = Field("200", title="PNG resolution (DPI)")


def _reader_warnings(converted: dwg.Converted | None) -> list[str]:
    if converted is None:
        return []
    out = [
        f"The DWG was read with {converted.reader}, not with AutoCAD. "
        "Compare important drawings with the original."
    ]
    if converted.problems:
        out.append(
            f"The DWG reader reported {converted.problems} problem(s); "
            "parts of the drawing may be missing."
        )
    return out


@register_operation
class DxfConvert(BaseOperation):
    id: ClassVar[str] = "cad.dxf_convert"
    title: ClassVar[str] = "CAD: DWG or DXF to PDF, PNG or SVG (to scale)"
    title_vi: ClassVar[str] = "CAD: DWG hoặc DXF sang PDF, PNG hoặc SVG (đúng tỉ lệ)"
    group: ClassVar[str] = "cad"
    input_types: ClassVar[list[str]] = [DXF, DWG] if _dwg_offered() else [DXF]
    output_types: ClassVar[list[str]] = ["application/pdf", "image/png", "image/svg+xml"]
    params_schema: ClassVar[type[BaseModel]] = DxfParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = DxfParams.model_validate(params)
        source, converted = inputs[0], None
        if dwg.is_dwg(source):
            ctx.progress(0.02, "Reading DWG")
            converted = dwg.to_dxf(source, ctx.work_dir)
            source = converted.path
        ctx.progress(0.3 if converted else 0.05, "Drawing")
        result = render.render(
            source,
            paper=p.paper,
            scale=p.scale,
            units=p.units,
            monochrome=p.monochrome,
            convert_legacy_vietnamese=p.convert_vietnamese_fonts,
        )
        out = ctx.output_dir / f"{inputs[0].stem or 'drawing'}.{p.target}"
        ctx.progress(0.8, "Writing")
        if p.target == "pdf":
            out.write_bytes(result.pdf)
        elif p.target == "png":
            render.to_png(result.pdf, out, int(p.dpi), get_settings().max_image_pixels)
        else:
            render.to_svg(result.pdf, out, result.paper_mm)
        with _lock:
            _results[str(out)] = (result, converted)
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        p = DxfParams.model_validate(params)
        with _lock:
            stored = _results.pop(str(outputs[0]), None)
        if stored is None:
            return FidelityReport(ok=False, warnings=["Drawing details are missing."])
        result, converted = stored
        warnings = _reader_warnings(converted) + list(result.warnings)
        if p.scale == "fit":
            warnings.append("Fitted to the paper: lengths on paper are not to a standard scale.")
        details: dict[str, object] = {
            "scale": p.scale,
            "unit": result.units,
            "paper_mm": [round(v, 1) for v in result.paper_mm],
            "drawing_on_paper_mm": [round(v, 2) for v in result.content_mm],
        }
        if converted:
            details["dwg_reader"] = converted.reader
        quiet = ("Fitted", "AutoCAD SHX", "Converted ", "The DWG was read")
        blocking = [w for w in warnings if not w.startswith(quiet)]
        return FidelityReport(ok=not blocking, warnings=warnings, details=details)


class NoParams(BaseModel):
    pass


class DwgToDxf(BaseOperation):
    id: ClassVar[str] = "cad.dwg_to_dxf"
    title: ClassVar[str] = "CAD: DWG to DXF"
    title_vi: ClassVar[str] = "CAD: DWG sang DXF"
    group: ClassVar[str] = "cad"
    input_types: ClassVar[list[str]] = [DWG]
    output_types: ClassVar[list[str]] = [DXF]
    params_schema: ClassVar[type[BaseModel]] = NoParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        ctx.progress(0.05, "Reading DWG")
        converted = dwg.to_dxf(inputs[0], ctx.work_dir)
        out = ctx.output_dir / f"{inputs[0].stem or 'drawing'}.dxf"
        converted.path.replace(out)
        with _lock:
            _readers[str(out)] = converted
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        with _lock:
            converted = _readers.pop(str(outputs[0]), None)
        if converted is None:
            return FidelityReport(ok=False, warnings=["Drawing details are missing."])
        doc = render.load(outputs[0])  # raises when the result cannot be opened
        count = len(doc.modelspace())
        warnings = _reader_warnings(converted)
        if count == 0:
            warnings.append("The model space of the result is empty.")
        return FidelityReport(
            ok=len(warnings) == 1,
            warnings=warnings,
            details={
                "dwg_reader": converted.reader,
                "dxf_version": doc.dxfversion,
                "objects_in_model_space": count,
            },
        )


if _dwg_offered():
    register_operation(DwgToDxf)
