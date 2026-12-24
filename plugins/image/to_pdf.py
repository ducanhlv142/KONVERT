"""Images → one PDF. JPEG and PNG are embedded as-is (no re-compression)."""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar, Literal

from pydantic import BaseModel, Field

from core.adapters import imaging, mupdf
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation
from plugins.image.common import RASTER_TYPES, READ_ONLY_TYPES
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
    input_types: ClassVar[list[str]] = [*RASTER_TYPES, *READ_ONLY_TYPES]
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
        pages, warnings = 0, []
        for path in inputs:
            loaded = imaging.open_image(path)
            pages += loaded.frames if loaded.ext == "tiff" else 1
            if loaded.frames > 1 and loaded.ext != "tiff":
                warnings.append(f"“{path.name}” moves; only its first picture is in the PDF.")
        ok = page_count(outputs[0]) == pages
        if not ok:
            warnings.append("Page count does not match the images.")
        return FidelityReport(ok=ok, warnings=warnings)
