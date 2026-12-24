"""Office documents: → PDF, and Office ↔ Office within the same family."""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar, Literal

from pydantic import BaseModel, Field, JsonValue

from core.adapters import mupdf, officetext, soffice
from core.detect import detect
from core.errors import ValidationFailed
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation

FAMILIES: dict[str, tuple[str, ...]] = {
    "text": ("docx", "doc", "odt", "rtf", "txt", "html"),
    "sheet": ("xlsx", "xls", "ods", "csv"),
    "slide": ("pptx", "ppt", "odp"),
}
MIMES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "doc": "application/msword",
    "odt": "application/vnd.oasis.opendocument.text",
    "rtf": "application/rtf",
    "txt": "text/plain",
    "html": "text/html",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "xls": "application/vnd.ms-excel",
    "ods": "application/vnd.oasis.opendocument.spreadsheet",
    "csv": "text/csv",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "ppt": "application/vnd.ms-powerpoint",
    "odp": "application/vnd.oasis.opendocument.presentation",
}
ALL_INPUT_TYPES = list(MIMES.values())


def family_of(ext: str) -> str | None:
    return next((f for f, exts in FAMILIES.items() if ext in exts), None)


CONTAINERS = {"docx", "xlsx", "pptx", "odt", "ods", "odp", "doc", "xls", "ppt"}


def source_ext(path: Path) -> str:
    """Real format of an Office file (by content), refusing files that only pretend to be one."""
    found = detect(path, path.name)
    ext, claimed = found.extension, path.suffix.lstrip(".").lower()
    if ext in ("ole", "zip", "bin"):
        ext = claimed
    if claimed in CONTAINERS and (found.confidence != "high" or ext in ("zip", "txt", "bin")):
        raise ValidationFailed(f"“{path.name}” is not a valid .{claimed} file.")
    if family_of(ext) is None:
        raise ValidationFailed(f"“{path.name}” is not a supported Office document.")
    return ext


class ToPdfParams(BaseModel):
    pass


@register_operation
class OfficeToPdf(BaseOperation):
    id: ClassVar[str] = "office.to_pdf"
    title: ClassVar[str] = "Office to PDF"
    title_vi: ClassVar[str] = "Office sang PDF"
    group: ClassVar[str] = "office"
    input_types: ClassVar[list[str]] = ALL_INPUT_TYPES
    output_types: ClassVar[list[str]] = ["application/pdf"]
    params_schema: ClassVar[type[BaseModel]] = ToPdfParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        src = inputs[0]
        ext = source_ext(src)
        ctx.progress(0.1, "Converting with LibreOffice")
        return [soffice.convert(src, ext, "pdf", ctx.output_dir, ctx.work_dir)]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        pdf = outputs[0]
        with mupdf.open_doc(pdf) as doc:
            pages = doc.page_count
            fonts = sorted({f[3].split("+")[-1] for p in doc for f in p.get_fonts()})
        warnings = [] if pages else ["The PDF has no pages."]
        details: dict[str, object] = {"pages": pages, "fonts": fonts}
        ext = detect(inputs[0], inputs[0].name).extension
        expected = officetext.source_text(inputs[0], ext)
        if expected is not None:
            with mupdf.open_doc(pdf) as doc:
                produced = " ".join(p.get_text() for p in doc)
            ratio, examples = officetext.missing_ratio(expected, produced)
            details["missing_words_ratio"] = round(ratio, 4)
            if ratio > 0.05:
                warnings.append(
                    f"{ratio:.0%} of the words in the source are missing or broken in the PDF "
                    f"(e.g. {', '.join(examples)})."
                )
        return FidelityReport(ok=not warnings, warnings=warnings, details=details)


def _refused() -> dict[str, JsonValue]:
    """A text cannot become a table, and nothing is converted to what it already is."""
    return {
        ext: [t for other in FAMILIES.values() for t in other if other != exts or t == ext]
        for exts in FAMILIES.values()
        for ext in exts
    }


class ConvertParams(BaseModel):
    target: Literal[
        "docx",
        "doc",
        "odt",
        "rtf",
        "txt",
        "html",
        "xlsx",
        "xls",
        "ods",
        "csv",
        "pptx",
        "ppt",
        "odp",
    ] = Field("docx", title="Convert to", json_schema_extra={"not_from": _refused()})


@register_operation
class OfficeConvert(BaseOperation):
    id: ClassVar[str] = "office.convert"
    title: ClassVar[str] = "Convert Office format"
    title_vi: ClassVar[str] = "Chuyển định dạng Office"
    group: ClassVar[str] = "office"
    input_types: ClassVar[list[str]] = ALL_INPUT_TYPES
    output_types: ClassVar[list[str]] = ALL_INPUT_TYPES
    params_schema: ClassVar[type[BaseModel]] = ConvertParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = ConvertParams.model_validate(params)
        src = inputs[0]
        ext = source_ext(src)
        family = family_of(ext)
        if p.target not in FAMILIES[family or ""]:
            raise ValidationFailed(
                f"A .{ext} file can only be converted to: {', '.join(FAMILIES[family or ''])}."
            )
        if ext == p.target:
            raise ValidationFailed(f"The file is already .{ext}.")
        ctx.progress(0.1, "Converting with LibreOffice")
        out = soffice.convert(src, ext, p.target, ctx.work_dir / "lo", ctx.work_dir)
        final = ctx.output_dir / out.name
        out.replace(final)
        return [final]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        ok = outputs[0].stat().st_size > 0
        return FidelityReport(ok=ok, warnings=[] if ok else ["The result is empty."])
