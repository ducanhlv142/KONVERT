"""Images → one PDF. JPEG and PNG are embedded as-is (no re-compression)."""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar, Literal

from pydantic import BaseModel, Field

from core.adapters import mupdf
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation
from plugins.pdf.common import page_count


class ImagesToPdfParams(BaseModel):
    page_size: Literal["fit", "a4", "letter"] = Field("fit", title="Page size")
    margin_mm: float = Field(0, ge=0, le=50, title="Margin (mm)")


@register_operation
class ImagesToPdf(BaseOperation):
    id: ClassVar[str] = "image.to_pdf"
    title: ClassVar[str] = "Images to PDF"
    title_vi: ClassVar[str] = "Ảnh sang PDF"
    group: ClassVar[str] = "image"
    input_types: ClassVar[list[str]] = [
        "image/jpeg",
        "image/png",
        "image/webp",
        "image/gif",
        "image/bmp",
        "image/tiff",
    ]
    output_types: ClassVar[list[str]] = ["application/pdf"]
    params_schema: ClassVar[type[BaseModel]] = ImagesToPdfParams
    max_inputs: ClassVar[int | None] = None

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = ImagesToPdfParams.model_validate(params)
        out = ctx.output_dir / "images.pdf"
        mupdf.images_to_pdf(inputs, out, p.page_size, p.margin_mm, ctx.work_dir)
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        ok = page_count(outputs[0]) == len(inputs)
        return FidelityReport(
            ok=ok, warnings=[] if ok else ["Page count does not match the images."]
        )
