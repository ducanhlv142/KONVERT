"""PDF ↔ images."""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar, Literal

from pydantic import BaseModel, Field

from core.adapters import mupdf
from core.pagespec import parse_pages
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation
from plugins.pdf.common import PDF, ensure_limit, page_count, stem


class ToImagesParams(BaseModel):
    format: Literal["png", "jpg", "webp", "tiff", "svg"] = Field(
        "png", title="Format", description="svg = stays sharp at any size (one file per page)."
    )
    dpi: int = Field(150, ge=36, le=600, title="Resolution (DPI)")
    pages: str = Field("all", title="Pages (e.g. 1-3,5 or all)")


@register_operation
class ToImages(BaseOperation):
    id: ClassVar[str] = "pdf.to_images"
    title: ClassVar[str] = "PDF to images"
    title_vi: ClassVar[str] = "PDF sang ảnh"
    group: ClassVar[str] = "pdf"
    input_types: ClassVar[list[str]] = [PDF]
    output_types: ClassVar[list[str]] = [
        "image/png", "image/jpeg", "image/webp", "image/tiff", "image/svg+xml",
    ]  # fmt: skip
    params_schema: ClassVar[type[BaseModel]] = ToImagesParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = ToImagesParams.model_validate(params)
        src = inputs[0]
        indexes = parse_pages(p.pages, page_count(src))
        ensure_limit(len(indexes))
        return mupdf.pdf_to_images(src, ctx.output_dir, stem(src), indexes, p.format, p.dpi)

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        expected = len(
            parse_pages(ToImagesParams.model_validate(params).pages, page_count(inputs[0]))
        )
        ok = len(outputs) == expected
        return FidelityReport(ok=ok, warnings=[] if ok else ["Some pages were not rendered."])
