"""Watermarks, page numbers and image stamps (signature, seal)."""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar, Literal

from pydantic import BaseModel, Field

from core.adapters import mupdf
from core.detect import detect
from core.errors import ValidationFailed
from core.pagespec import parse_pages
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation
from plugins.pdf.common import PDF, check_outputs, page_count, stem


class WatermarkParams(BaseModel):
    text: str = Field(min_length=1, max_length=200, title="Text")
    size: float = Field(48, ge=6, le=400, title="Font size")
    color: str = Field("#888888", pattern=r"^#[0-9a-fA-F]{6}$", title="Colour")
    opacity: float = Field(0.3, ge=0.05, le=1, title="Opacity")
    angle: float = Field(45, ge=-180, le=180, title="Angle (degrees, counter-clockwise)")
    tile: bool = Field(False, title="Repeat across the page")
    pages: str = Field("all", title="Pages (e.g. 1-3,5 or all)")


@register_operation
class Watermark(BaseOperation):
    id: ClassVar[str] = "pdf.watermark"
    title: ClassVar[str] = "Text watermark"
    title_vi: ClassVar[str] = "Watermark chữ"
    group: ClassVar[str] = "pdf"
    input_types: ClassVar[list[str]] = [PDF]
    output_types: ClassVar[list[str]] = [PDF]
    params_schema: ClassVar[type[BaseModel]] = WatermarkParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = WatermarkParams.model_validate(params)
        src = inputs[0]
        indexes = parse_pages(p.pages, page_count(src))
        out = ctx.output_dir / f"{stem(src)}_watermarked.pdf"
        style = mupdf.TextStyle(p.size, p.color, p.opacity, p.angle)
        mupdf.watermark_text(src, out, p.text, style, indexes, p.tile)
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        return check_outputs(outputs, [page_count(inputs[0])])


class PageNumberParams(BaseModel):
    template: str = Field(
        "{n}", max_length=100, title="Format ({n} = number, {total} = page count)"
    )
    position: Literal[
        "bottom-center", "bottom-right", "bottom-left", "top-center", "top-right", "top-left"
    ] = Field("bottom-center", title="Position")
    start: int = Field(1, ge=0, le=100000, title="Start at")
    size: float = Field(11, ge=6, le=48, title="Font size")
    margin: float = Field(28, ge=0, le=200, title="Margin (points)")
    color: str = Field("#000000", pattern=r"^#[0-9a-fA-F]{6}$", title="Colour")
    pages: str = Field("all", title="Pages (e.g. 2-10 or all)")


@register_operation
class PageNumbers(BaseOperation):
    id: ClassVar[str] = "pdf.page_numbers"
    title: ClassVar[str] = "Add page numbers"
    title_vi: ClassVar[str] = "Đánh số trang"
    group: ClassVar[str] = "pdf"
    input_types: ClassVar[list[str]] = [PDF]
    output_types: ClassVar[list[str]] = [PDF]
    params_schema: ClassVar[type[BaseModel]] = PageNumberParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = PageNumberParams.model_validate(params)
        if "{n}" not in p.template:
            raise ValidationFailed("The format must contain {n}.")
        src = inputs[0]
        indexes = parse_pages(p.pages, page_count(src))
        out = ctx.output_dir / f"{stem(src)}_numbered.pdf"
        mupdf.number_pages(
            src, out, p.template, p.position, p.start, p.size, p.margin, p.color, indexes
        )
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        return check_outputs(outputs, [page_count(inputs[0])])


class StampParams(BaseModel):
    x_pct: float = Field(80, ge=0, le=100, title="Centre X (% of page width)")
    y_pct: float = Field(85, ge=0, le=100, title="Centre Y (% of page height)")
    width_pct: float = Field(25, ge=1, le=100, title="Width (% of page width)")
    pages: str = Field("all", title="Pages (e.g. 1 or 1-3 or all)")


@register_operation
class StampImage(BaseOperation):
    """Inputs: the PDF and the image, in any order (PNG with transparency works best)."""

    id: ClassVar[str] = "pdf.stamp_image"
    title: ClassVar[str] = "Stamp image (signature, seal)"
    title_vi: ClassVar[str] = "Chèn ảnh (chữ ký, con dấu)"
    group: ClassVar[str] = "pdf"
    input_types: ClassVar[list[str]] = [PDF, "image/png", "image/jpeg"]
    output_types: ClassVar[list[str]] = [PDF]
    params_schema: ClassVar[type[BaseModel]] = StampParams
    min_inputs: ClassVar[int] = 2
    max_inputs: ClassVar[int | None] = 2
    needs: ClassVar[list[list[str]]] = [[PDF], ["image/png", "image/jpeg"]]

    @staticmethod
    def _pair(inputs: list[Path]) -> tuple[Path, Path]:
        kinds = [detect(path).extension for path in inputs]
        if sorted(k == "pdf" for k in kinds) != [False, True] or not {"png", "jpg"} & {*kinds}:
            raise ValidationFailed("Choose one PDF and one PNG or JPEG image.")
        first, second = inputs
        return (first, second) if kinds[0] == "pdf" else (second, first)

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = StampParams.model_validate(params)
        src, image = self._pair(inputs)
        indexes = parse_pages(p.pages, page_count(src))
        out = ctx.output_dir / f"{stem(src)}_stamped.pdf"
        ctx.work_dir.mkdir(parents=True, exist_ok=True)
        mupdf.stamp_image(src, image, out, p.x_pct, p.y_pct, p.width_pct, indexes)
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        return check_outputs(outputs, [page_count(self._pair(inputs)[0])])
