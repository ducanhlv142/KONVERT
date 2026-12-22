"""DXF to PDF / PNG / SVG at a chosen scale."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import ClassVar, Literal

from pydantic import BaseModel, Field

from core.config import get_settings
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation
from plugins.cad import render

DXF = "image/vnd.dxf"

# Results of `run` handed to `validate_output` (same process, one after the other).
_results: dict[str, render.Rendered] = {}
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


@register_operation
class DxfConvert(BaseOperation):
    id: ClassVar[str] = "cad.dxf_convert"
    title: ClassVar[str] = "CAD: DXF to PDF, PNG or SVG (to scale)"
    title_vi: ClassVar[str] = "CAD: DXF sang PDF, PNG hoặc SVG (đúng tỉ lệ)"
    group: ClassVar[str] = "cad"
    input_types: ClassVar[list[str]] = [DXF]
    output_types: ClassVar[list[str]] = ["application/pdf", "image/png", "image/svg+xml"]
    params_schema: ClassVar[type[BaseModel]] = DxfParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = DxfParams.model_validate(params)
        ctx.progress(0.05, "Drawing")
        result = render.render(
            inputs[0],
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
            _results[str(out)] = result
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        p = DxfParams.model_validate(params)
        with _lock:
            result = _results.pop(str(outputs[0]), None)
        if result is None:
            return FidelityReport(ok=False, warnings=["Drawing details are missing."])
        warnings = list(result.warnings)
        if p.scale == "fit":
            warnings.append("Fitted to the paper: lengths on paper are not to a standard scale.")
        details = {
            "scale": p.scale,
            "unit": result.units,
            "paper_mm": [round(v, 1) for v in result.paper_mm],
            "drawing_on_paper_mm": [round(v, 2) for v in result.content_mm],
        }
        quiet = ("Fitted", "AutoCAD SHX", "Converted ")
        blocking = [w for w in warnings if not w.startswith(quiet)]
        return FidelityReport(ok=not blocking, warnings=warnings, details=details)
