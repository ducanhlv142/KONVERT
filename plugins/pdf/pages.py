"""Merge, split, rotate, reorder/delete and extract pages."""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar, Literal

from pydantic import BaseModel, Field, JsonValue

from core.adapters import mupdf, qpdf
from core.errors import OperationFailed, ValidationFailed
from core.pagespec import parse_groups, parse_pages
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation
from plugins.pdf.common import PDF, check_outputs, ensure_limit, page_count, stem


class NoParams(BaseModel):
    pass


@register_operation
class Merge(BaseOperation):
    id: ClassVar[str] = "pdf.merge"
    title: ClassVar[str] = "Merge PDFs"
    title_vi: ClassVar[str] = "Gộp PDF"
    group: ClassVar[str] = "pdf"
    input_types: ClassVar[list[str]] = [PDF]
    output_types: ClassVar[list[str]] = [PDF]
    params_schema: ClassVar[type[BaseModel]] = NoParams
    min_inputs: ClassVar[int] = 2
    max_inputs: ClassVar[int | None] = None

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        out = ctx.output_dir / "merged.pdf"
        ctx.progress(0.1, "Merging")
        qpdf.merge(inputs, out)
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        return check_outputs(outputs, [sum(page_count(p) for p in inputs)])


def _only(mode: str) -> dict[str, JsonValue]:
    return {"show_if": {"mode": [mode]}}


class SplitParams(BaseModel):
    mode: Literal["ranges", "every_n", "each_page", "bookmarks", "size"] = Field(
        "each_page", title="Split by"
    )
    ranges: str = Field(
        "1,2-", title="Page ranges, e.g. 1-3,4-6,7-", json_schema_extra=_only("ranges")
    )
    every_n: int = Field(
        2, ge=1, le=10_000, title="Pages per file", json_schema_extra=_only("every_n")
    )
    max_mb: float = Field(
        10, gt=0, le=2048, title="Largest file size (MB)", json_schema_extra=_only("size")
    )


@register_operation
class Split(BaseOperation):
    id: ClassVar[str] = "pdf.split"
    title: ClassVar[str] = "Split PDF"
    title_vi: ClassVar[str] = "Tách PDF"
    group: ClassVar[str] = "pdf"
    input_types: ClassVar[list[str]] = [PDF]
    output_types: ClassVar[list[str]] = [PDF]
    params_schema: ClassVar[type[BaseModel]] = SplitParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = SplitParams.model_validate(params)
        src = inputs[0]
        total = page_count(src)
        groups = self._groups(p, src, total)
        ensure_limit(len(groups))
        outs = [ctx.output_dir / f"{stem(src)}_part{i + 1:03d}.pdf" for i in range(len(groups))]
        ctx.progress(0.3, f"Writing {len(outs)} file(s)")
        qpdf.split_groups(src, groups, outs)
        return outs

    def _groups(self, p: SplitParams, src: Path, total: int) -> list[list[int]]:
        if p.mode == "ranges":
            return parse_groups(p.ranges, total)
        if p.mode == "each_page":
            return [[i] for i in range(total)]
        if p.mode == "every_n":
            return [list(range(i, min(i + p.every_n, total))) for i in range(0, total, p.every_n)]
        if p.mode == "bookmarks":
            starts = sorted({page for _, page in mupdf.toc_level1(src)} | {0})
            if len(starts) < 2:
                raise OperationFailed("This PDF has no top-level bookmarks to split by.")
            bounds = [*starts, total]
            return [list(range(a, b)) for a, b in zip(bounds, bounds[1:], strict=False) if b > a]
        return qpdf.group_by_size(src, int(p.max_mb * 1024 * 1024))

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        p = SplitParams.model_validate(params)
        total = page_count(inputs[0])
        if p.mode == "ranges":
            return check_outputs(outputs, [len(g) for g in parse_groups(p.ranges, total)])
        report = check_outputs(outputs, [page_count(o) for o in outputs])  # files are readable
        if sum(page_count(o) for o in outputs) != total:  # other modes partition the document
            report.ok = False
            report.warnings.append("The parts do not add up to the original page count.")
        return report


class RotateParams(BaseModel):
    angle: Literal[90, 180, 270] = Field(90, title="Rotate clockwise by (degrees)")
    pages: str = Field("all", title="Pages (e.g. 1-3,5 or all)")


@register_operation
class Rotate(BaseOperation):
    id: ClassVar[str] = "pdf.rotate"
    title: ClassVar[str] = "Rotate pages"
    title_vi: ClassVar[str] = "Xoay trang"
    group: ClassVar[str] = "pdf"
    input_types: ClassVar[list[str]] = [PDF]
    output_types: ClassVar[list[str]] = [PDF]
    params_schema: ClassVar[type[BaseModel]] = RotateParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = RotateParams.model_validate(params)
        src = inputs[0]
        total = page_count(src)
        chosen = set(parse_pages(p.pages, total))
        out = ctx.output_dir / f"{stem(src)}_rotated.pdf"
        qpdf.build(src, [(i, p.angle if i in chosen else 0) for i in range(total)], out)
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        return check_outputs(outputs, [page_count(inputs[0])], inputs[0])


class PageRef(BaseModel):
    page: int = Field(ge=1)
    rotate: Literal[0, 90, 180, 270] = 0


class OrganizeParams(BaseModel):
    """Output pages in order. Pages left out are deleted; a page may appear more than once."""

    pages: list[PageRef] = Field(min_length=1, max_length=5000)


@register_operation
class Organize(BaseOperation):
    id: ClassVar[str] = "pdf.organize"
    title: ClassVar[str] = "Reorder, rotate or delete pages"
    title_vi: ClassVar[str] = "Sắp xếp, xoay, xoá trang"
    group: ClassVar[str] = "pdf"
    input_types: ClassVar[list[str]] = [PDF]
    output_types: ClassVar[list[str]] = [PDF]
    params_schema: ClassVar[type[BaseModel]] = OrganizeParams

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = OrganizeParams.model_validate(params)
        src = inputs[0]
        total = page_count(src)
        for ref in p.pages:
            if ref.page > total:
                raise ValidationFailed(f"Page {ref.page} is out of range (1–{total}).")
        out = ctx.output_dir / f"{stem(src)}_organized.pdf"
        qpdf.build(src, [(r.page - 1, r.rotate) for r in p.pages], out)
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        return check_outputs(outputs, [len(OrganizeParams.model_validate(params).pages)])


class ExtractParams(BaseModel):
    pages: str = Field("1", title="Pages to extract (e.g. 2-4,7)")


@register_operation
class Extract(BaseOperation):
    id: ClassVar[str] = "pdf.extract"
    title: ClassVar[str] = "Extract pages"
    title_vi: ClassVar[str] = "Trích trang"
    group: ClassVar[str] = "pdf"
    input_types: ClassVar[list[str]] = [PDF]
    output_types: ClassVar[list[str]] = [PDF]
    params_schema: ClassVar[type[BaseModel]] = ExtractParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = ExtractParams.model_validate(params)
        src = inputs[0]
        indexes = parse_pages(p.pages, page_count(src))
        out = ctx.output_dir / f"{stem(src)}_extract.pdf"
        qpdf.build(src, [(i, 0) for i in indexes], out)
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        p = ExtractParams.model_validate(params)
        return check_outputs(outputs, [len(parse_pages(p.pages, page_count(inputs[0])))])
