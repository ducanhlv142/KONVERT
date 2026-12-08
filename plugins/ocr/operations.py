"""OCR operations: searchable PDF from a scan, from photos, and plain text."""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar, Literal

from pydantic import BaseModel, Field

from core.adapters import mupdf
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation
from plugins.ocr import engine
from plugins.ocr.engine import Language, Mode, Resolution

PDF = "application/pdf"
IMAGES = [
    "image/jpeg", "image/png", "image/webp", "image/tiff", "image/bmp",
    "image/gif", "image/heic", "image/avif",
]  # fmt: skip

_LANG_TITLE = "Language"
_LANG_DESC = "vie = Vietnamese (also reads plain Latin letters); vie+eng is slower."


def _stem(path: Path, fallback: str = "document") -> str:
    return path.stem or fallback


class OcrPdfParams(BaseModel):
    language: Language = Field("vie", title=_LANG_TITLE, description=_LANG_DESC)
    mode: Mode = Field(
        "skip",
        title="Pages that already have text",
        description="skip = leave them as they are; redo = replace an old invisible OCR layer "
        "(pages with visible text are always kept).",
    )
    auto_rotate: bool = Field(True, title="Turn sideways or upside-down pages upright")
    resolution: Resolution = Field(
        "auto", title="OCR resolution (DPI)", description="auto = the scan's own resolution."
    )


@register_operation
class OcrPdf(BaseOperation):
    id: ClassVar[str] = "ocr.pdf"
    title: ClassVar[str] = "OCR: make a scanned PDF searchable"
    title_vi: ClassVar[str] = "OCR: PDF scan thành PDF tìm kiếm được"
    group: ClassVar[str] = "ocr"
    input_types: ClassVar[list[str]] = [PDF]
    output_types: ClassVar[list[str]] = [PDF]
    params_schema: ClassVar[type[BaseModel]] = OcrPdfParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = OcrPdfParams.model_validate(params)
        src = inputs[0]
        out = ctx.output_dir / f"{_stem(src)}_ocr.pdf"
        result = engine.ocr_pdf(
            src, out, ctx.work_dir / "ocr", language=p.language, mode=p.mode,
            auto_rotate=p.auto_rotate, resolution=p.resolution, progress=ctx.progress,
        )  # fmt: skip
        engine.remember(out, result)
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        rep = engine.report(engine.recall(outputs[0]), layer_pdf=outputs[0])
        if _pages(inputs[0]) != _pages(outputs[0]):
            rep.ok = False
            rep.warnings.append("The page count changed.")
        return rep


class OcrImagesParams(BaseModel):
    language: Language = Field("vie", title=_LANG_TITLE, description=_LANG_DESC)
    auto_rotate: bool = Field(True, title="Turn sideways or upside-down pages upright")
    page_size: Literal["fit", "a4", "letter"] = Field("fit", title="Page size")


@register_operation
class OcrImages(BaseOperation):
    id: ClassVar[str] = "ocr.images_to_pdf"
    title: ClassVar[str] = "OCR: photos/scans to searchable PDF"
    title_vi: ClassVar[str] = "OCR: ảnh chụp/scan thành PDF tìm kiếm được"
    group: ClassVar[str] = "ocr"
    input_types: ClassVar[list[str]] = IMAGES
    output_types: ClassVar[list[str]] = [PDF]
    params_schema: ClassVar[type[BaseModel]] = OcrImagesParams
    max_inputs: ClassVar[int | None] = None

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = OcrImagesParams.model_validate(params)
        assembled = ctx.work_dir / "assembled.pdf"
        ctx.progress(0.02, "Assembling pages")
        # Photos without a resolution are laid out as 300 dpi pages, so "auto" OCR reads them at
        # their own pixel size (no resampling).
        mupdf.images_to_pdf(inputs, assembled, p.page_size, 0, ctx.work_dir / "img", 300)
        out = ctx.output_dir / f"{_stem(inputs[0], 'scan')}_ocr.pdf"
        result = engine.ocr_pdf(
            assembled, out, ctx.work_dir / "ocr", language=p.language, mode="skip",
            auto_rotate=p.auto_rotate, resolution="auto", progress=ctx.progress,
        )  # fmt: skip
        engine.remember(out, result)
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        return engine.report(engine.recall(outputs[0]), layer_pdf=outputs[0])


class OcrTextParams(BaseModel):
    language: Language = Field("vie", title=_LANG_TITLE, description=_LANG_DESC)
    auto_rotate: bool = Field(True, title="Turn sideways or upside-down pages upright")
    resolution: Resolution = Field(
        "auto", title="OCR resolution (DPI)", description="auto = the scan's own resolution."
    )


@register_operation
class OcrText(BaseOperation):
    id: ClassVar[str] = "ocr.to_text"
    title: ClassVar[str] = "OCR: extract text (TXT)"
    title_vi: ClassVar[str] = "OCR: trích văn bản (TXT)"
    group: ClassVar[str] = "ocr"
    input_types: ClassVar[list[str]] = [PDF, *IMAGES]
    output_types: ClassVar[list[str]] = ["text/plain"]
    params_schema: ClassVar[type[BaseModel]] = OcrTextParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = OcrTextParams.model_validate(params)
        src = inputs[0]
        out = ctx.output_dir / f"{_stem(src)}.txt"
        if _is_pdf(src):
            searchable = ctx.work_dir / "searchable.pdf"
            result = engine.ocr_pdf(
                src, searchable, ctx.work_dir / "ocr", language=p.language, mode="skip",
                auto_rotate=p.auto_rotate, resolution=p.resolution, progress=ctx.progress,
            )  # fmt: skip
            # Pages that already had text keep their own text; the others get the OCR result.
            existing = mupdf.page_texts(searchable, [r.index for r in result.pages])
            texts = [
                r.text if r.status == "ocr" else existing[n] for n, r in enumerate(result.pages)
            ]
        else:
            texts, result = engine.ocr_image(
                src, ctx.work_dir / "ocr", language=p.language, auto_rotate=p.auto_rotate
            )
        out.write_text(engine.join_pages(texts), encoding="utf-8")
        engine.remember(out, result)
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        rep = engine.report(engine.recall(outputs[0]))
        if not outputs[0].read_text(encoding="utf-8").strip():
            rep.ok = False
            rep.warnings.append("No text was found.")
        return rep


def _is_pdf(path: Path) -> bool:
    with path.open("rb") as fh:
        return fh.read(1024).find(b"%PDF-") != -1


def _pages(path: Path) -> int:
    with mupdf.open_doc(path) as doc:
        return int(doc.page_count)
