"""PDF compression: lossless re-packing, or lossy image downsampling via Ghostscript."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import ClassVar, Literal

from pydantic import BaseModel, Field

from core.adapters import mupdf, qpdf
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation
from plugins.pdf.common import PDF, check_outputs, page_count, stem


class CompressParams(BaseModel):
    level: Literal["lossless", "low", "medium", "high"] = Field(
        "lossless",
        title="Level",
        description="lossless never touches content or images; low/medium/high downsample images.",
    )


@register_operation
class Compress(BaseOperation):
    id: ClassVar[str] = "pdf.compress"
    title: ClassVar[str] = "Compress PDF"
    title_vi: ClassVar[str] = "Nén PDF"
    group: ClassVar[str] = "pdf"
    input_types: ClassVar[list[str]] = [PDF]
    output_types: ClassVar[list[str]] = [PDF]
    params_schema: ClassVar[type[BaseModel]] = CompressParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = CompressParams.model_validate(params)
        src = inputs[0]
        out = ctx.output_dir / f"{stem(src)}_compressed.pdf"
        ctx.progress(0.1, "Compressing")
        if p.level == "lossless":
            qpdf.compress_lossless(src, out)
        else:
            qpdf.open_pdf(src).close()  # reject encrypted/damaged files with a clear message
            mupdf.compress_images(src, out, p.level)
        if out.stat().st_size >= src.stat().st_size:
            shutil.copyfile(src, out)  # never return something bigger than the input
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        report = check_outputs(outputs, [page_count(inputs[0])])
        before, after = inputs[0].stat().st_size, outputs[0].stat().st_size
        report.details.update(size_before=before, size_after=after)
        if before == after:
            report.warnings.append("The file could not be made smaller; the original is returned.")
        if mupdf.extract_text(inputs[0]) != mupdf.extract_text(outputs[0]):
            report.ok = False
            report.warnings.append("Extracted text differs from the original.")
        return report
