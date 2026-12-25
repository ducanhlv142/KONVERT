"""Office documents: → PDF, and Office ↔ Office within the same family.

Files of Pages, Numbers, Keynote and WordPerfect can be read, not written."""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar, Literal

from pydantic import BaseModel, Field, JsonValue

from core import ole
from core.adapters import iwork, mupdf, officetext, soffice
from core.detect import detect
from core.errors import OperationFailed, ValidationFailed
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation

FAMILIES: dict[str, tuple[str, ...]] = {
    "text": ("docx", "doc", "odt", "rtf", "txt", "html"),
    "sheet": ("xlsx", "xls", "ods", "csv"),
    "slide": ("pptx", "ppt", "odp"),
}
READ_ONLY = {
    "pages": "text", "wpd": "text", "fodt": "text",
    "numbers": "sheet", "fods": "sheet",
    "key": "slide", "fodp": "slide",
}  # fmt: skip
_PROGRAMS = {"text": "Writer", "sheet": "Calc", "slide": "Impress"}
_APPS = {"pages": "Pages", "numbers": "Numbers", "key": "Keynote"}
IWORK = set(_APPS)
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
WRITTEN_TYPES = list(MIMES.values())
ALL_INPUT_TYPES = [
    *WRITTEN_TYPES,
    "application/vnd.apple.pages",
    "application/vnd.apple.numbers",
    "application/vnd.apple.keynote",
    "application/vnd.wordperfect",
    "application/vnd.oasis.opendocument.text-flat-xml",
    "application/vnd.oasis.opendocument.spreadsheet-flat-xml",
    "application/vnd.oasis.opendocument.presentation-flat-xml",
]


def family_of(ext: str) -> str | None:
    return next((f for f, exts in FAMILIES.items() if ext in exts), READ_ONLY.get(ext))


CONTAINERS = {"docx", "xlsx", "pptx", "odt", "ods", "odp", "doc", "xls", "ppt", *IWORK}


def source_ext(path: Path) -> str:
    """Real format of an Office file (by content), refusing files that only pretend to be one."""
    found = detect(path, path.name)
    ext, claimed = found.extension, path.suffix.lstrip(".").lower()
    if ext in ("ole", *CONTAINERS) and "EncryptedPackage" in ole.names(path):
        raise ValidationFailed(
            f"“{path.name}” is protected with a password. Remove the password in {_APPS.get(ext, 'Office')} first."
        )
    if ext in ("ole", "zip", "bin"):
        ext = claimed
    if ext in IWORK and iwork.locked(path):
        raise ValidationFailed(
            f"“{path.name}” is protected with a password. Remove the password in {_APPS[ext]} first."
        )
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
        if ext in IWORK and (found := iwork.inspect(src)) and found.pdf:
            out = ctx.output_dir / f"{src.stem or 'document'}.pdf"
            out.write_bytes(found.pdf)  # made by Apple's program itself, so nothing is closer
            return [out]
        ctx.progress(0.1, "Converting with LibreOffice")
        program = _PROGRAMS[family_of(ext) or "text"]
        return [soffice.convert(src, ext, "pdf", ctx.output_dir, ctx.work_dir, program)]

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
        limit = 0.05
        if ext in IWORK and (found := iwork.inspect(inputs[0])):
            details["made_by"] = "LibreOffice" if found.pdf is None else _APPS[ext]
            if found.pdf is None:
                warnings += _apple_warnings(found)
                expected, limit = found.text, 0.2  # notes of the speaker are not on the slides
        elif expected is None and ext in ("docx", "xlsx", "pptx"):
            # LibreOffice repairs damaged files on its own and does not say what it left out.
            warnings.append(
                "The text of this file could not be read, so the result was not compared with it. "
                "The file may be damaged: check the result."
            )
        if expected is not None:
            with mupdf.open_doc(pdf) as doc:
                produced = " ".join(p.get_text() for p in doc)
            ratio, examples = officetext.missing_ratio(expected, produced)
            details["missing_words_ratio"] = round(ratio, 4)
            if ratio > limit and (limit == 0.05 or len(examples) > 4):
                warnings.append(
                    f"{ratio:.0%} of the words in the source are missing or broken in the PDF "
                    f"(e.g. {', '.join(examples)})."
                )
        return FidelityReport(ok=not warnings, warnings=warnings, details=details)


def _apple_warnings(found: iwork.Contents) -> list[str]:
    if not found.charts:
        return []
    return [f"{found.charts} charts could not be read and are missing in the result."]


def _refused() -> dict[str, JsonValue]:
    """A text cannot become a table, and nothing is converted to what it already is."""
    return {
        ext: [t for family, exts in FAMILIES.items() for t in exts if family != own or t == ext]
        for own, ext in (
            *((family, ext) for family, exts in FAMILIES.items() for ext in exts),
            *((family, ext) for ext, family in READ_ONLY.items()),
        )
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
    output_types: ClassVar[list[str]] = WRITTEN_TYPES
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
        try:
            out = soffice.convert(src, ext, p.target, ctx.work_dir / "lo", ctx.work_dir)
        except OperationFailed as exc:
            if ext in IWORK and (found := iwork.inspect(src)) and found.pdf:
                raise OperationFailed(
                    f"This {_APPS[ext]} file could not be converted, but “Office to PDF” can: "
                    "the file holds a finished PDF."
                ) from exc
            raise
        final = ctx.output_dir / out.name
        out.replace(final)
        return [final]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        if outputs[0].stat().st_size == 0:
            return FidelityReport(ok=False, warnings=["The result is empty."])
        report = FidelityReport()
        if detect(inputs[0], inputs[0].name).extension not in IWORK:
            return report
        found = iwork.inspect(inputs[0])
        produced = officetext.every_text(outputs[0])
        if found is None:
            return report
        report.warnings += _apple_warnings(found)
        if produced is not None:
            ratio, examples = officetext.missing_ratio(found.text, produced)
            report.details["missing_words_ratio"] = round(ratio, 4)
            if ratio > 0.2 and len(examples) > 4:
                report.warnings.append(
                    f"{ratio:.0%} of the words in the source are missing or broken in the result "
                    f"(e.g. {', '.join(examples)})."
                )
        report.ok = not report.warnings
        return report
