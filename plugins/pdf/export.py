"""PDF → editable formats (DOCX, text, HTML)."""

from __future__ import annotations

import logging
from html import escape
from pathlib import Path
from typing import ClassVar, Literal

from pydantic import BaseModel, Field

from core.adapters import mupdf, officetext
from core.pagespec import parse_pages
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation
from plugins.pdf.common import PDF, page_count, stem

logging.getLogger("pdf2docx").setLevel(logging.WARNING)


class ToDocxParams(BaseModel):
    pages: str = Field("all", title="Pages (e.g. 1-3,5 or all)")


@register_operation
class ToDocx(BaseOperation):
    """Layout reconstruction with pdf2docx. Good for text documents with tables; complex
    layouts, scans and unusual fonts will not match the PDF exactly (see docs/LIMITATIONS.md)."""

    id: ClassVar[str] = "pdf.to_docx"
    title: ClassVar[str] = "PDF to Word"
    title_vi: ClassVar[str] = "PDF sang Word"
    group: ClassVar[str] = "pdf"
    input_types: ClassVar[list[str]] = [PDF]
    output_types: ClassVar[list[str]] = [
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    ]
    params_schema: ClassVar[type[BaseModel]] = ToDocxParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        from pdf2docx import Converter

        p = ToDocxParams.model_validate(params)
        src = inputs[0]
        indexes = parse_pages(p.pages, page_count(src))  # also rejects encrypted/damaged files
        out = ctx.output_dir / f"{stem(src)}.docx"
        ctx.progress(0.1, "Rebuilding the layout")
        converter = Converter(str(src))
        try:
            converter.convert(str(out), pages=indexes)
        finally:
            converter.close()
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        p = ToDocxParams.model_validate(params)
        src = inputs[0]
        indexes = parse_pages(p.pages, page_count(src))
        with mupdf.open_doc(src) as doc:
            pdf_text = " ".join(doc[i].get_text() for i in indexes)
        warnings: list[str] = []
        details: dict[str, object] = {}
        if not pdf_text.strip():
            warnings.append(
                "This PDF has no text layer (scanned?). The Word file will contain pictures only; "
                "run OCR first."
            )
        else:
            produced = officetext.source_text(outputs[0], "docx") or ""
            ratio, examples = officetext.missing_ratio(pdf_text, produced)
            details["missing_words_ratio"] = round(ratio, 4)
            if ratio > 0.1:
                warnings.append(
                    f"{ratio:.0%} of the words did not make it into the Word file "
                    f"(e.g. {', '.join(examples)})."
                )
        return FidelityReport(ok=not warnings, warnings=warnings, details=details)


class ToTextParams(BaseModel):
    format: Literal["txt", "html"] = Field("txt", title="Format")
    pages: str = Field("all", title="Pages (e.g. 1-3,5 or all)")


@register_operation
class ToText(BaseOperation):
    id: ClassVar[str] = "pdf.to_text"
    title: ClassVar[str] = "PDF to text / HTML"
    title_vi: ClassVar[str] = "PDF sang văn bản / HTML"
    group: ClassVar[str] = "pdf"
    input_types: ClassVar[list[str]] = [PDF]
    output_types: ClassVar[list[str]] = ["text/plain", "text/html"]
    params_schema: ClassVar[type[BaseModel]] = ToTextParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = ToTextParams.model_validate(params)
        src = inputs[0]
        indexes = parse_pages(p.pages, page_count(src))
        out = ctx.output_dir / f"{stem(src)}.{p.format}"
        with mupdf.open_doc(src) as doc:
            if p.format == "txt":
                body = "\n\n".join(doc[i].get_text() for i in indexes)
            else:
                pages = "\n".join(
                    f'<section id="page-{i + 1}">\n{doc[i].get_text("xhtml")}\n</section>'
                    for i in indexes
                )
                body = (
                    '<!DOCTYPE html>\n<html lang="vi"><head><meta charset="utf-8">'
                    f"<title>{escape(stem(src))}</title></head>\n<body>\n{pages}\n</body></html>"
                )
        out.write_text(body, encoding="utf-8")
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        if not outputs[0].read_text(encoding="utf-8").strip():
            return FidelityReport(
                ok=False, warnings=["No text was found. If this is a scan, run OCR first."]
            )
        return FidelityReport()
