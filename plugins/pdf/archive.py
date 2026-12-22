"""PDF to PDF/A (long-term archiving): Ghostscript converts, veraPDF checks the result."""

from __future__ import annotations

import unicodedata
from collections import Counter
from pathlib import Path
from threading import Lock
from typing import ClassVar, Literal

from pydantic import BaseModel, Field

from core.adapters import ghostscript, mupdf, qpdf, verapdf
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation
from plugins.pdf.common import PDF, check_outputs, page_count, stem

# what was removed before conversion, by output file (the check runs right after `run`)
_removed: dict[str, qpdf.ArchiveRisks] = {}
_lock = Lock()


def _letters(text: str, fold: bool = False) -> list[str]:
    """The characters of `text` without spaces, sorted: equal lists mean only the order differs."""
    if fold:
        text = unicodedata.normalize("NFKC", text)
    return sorted(c for c in text if not c.isspace())


def _describe(lost: Counter[str], gained: Counter[str]) -> str:
    """e.g. "Đ ×2 became Ò ×2" or "lost: a b; new: c" (a few characters only)."""

    def show(counter: Counter[str]) -> str:
        return " ".join(f"{c}×{n}" if n > 1 else c for c, n in list(counter.items())[:8])

    if lost and gained:
        return f"{show(lost)} became {show(gained)}"
    return f"lost {show(lost)}" if lost else f"unexpected {show(gained)}"


class PdfaParams(BaseModel):
    level: Literal["2b", "1b", "3b"] = Field(
        "2b",
        title="PDF/A level",
        description="2b suits most archives. 1b is older and more restrictive; 3b also allows attachments.",
    )


@register_operation
class ToPdfa(BaseOperation):
    id: ClassVar[str] = "pdf.to_pdfa"
    title: ClassVar[str] = "Convert PDF to PDF/A"
    title_vi: ClassVar[str] = "Chuyển PDF sang PDF/A (lưu trữ)"
    group: ClassVar[str] = "pdf"
    input_types: ClassVar[list[str]] = [PDF]
    output_types: ClassVar[list[str]] = [PDF]
    params_schema: ClassVar[type[BaseModel]] = PdfaParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = PdfaParams.model_validate(params)
        src = inputs[0]
        out = ctx.output_dir / f"{stem(src)}_pdfa.pdf"
        ctx.progress(0.1, "Preparing")
        clean = ctx.work_dir / "clean.pdf"
        ctx.work_dir.mkdir(parents=True, exist_ok=True)
        risks = qpdf.strip_for_archive(src, clean, keep_attachments=p.level == "3b")
        with _lock:
            _removed[str(out)] = risks
        ctx.progress(0.3, "Converting to PDF/A")
        ghostscript.to_pdfa(clean, out, p.level, risks.title or stem(src), ctx.work_dir / "gs")
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        p = PdfaParams.model_validate(params)
        src, out = inputs[0], outputs[0]
        report = check_outputs(outputs, [page_count(src)])
        warnings = report.warnings
        with _lock:
            risks = _removed.pop(str(out), qpdf.ArchiveRisks(0, False, ""))
        if risks.attachments:
            warnings.append(
                f"{risks.attachments} attached file(s) are not allowed in PDF/A-{p.level} and were removed."
            )
        if risks.javascript:
            warnings.append("JavaScript in the file is not allowed in PDF/A and was removed.")
        missing = mupdf.unembedded_fonts(src)
        if missing:
            warnings.append(
                "These fonts were not embedded in the original and were replaced by similar ones: "
                + ", ".join(missing[:5])
                + ". Check the result."
            )
        # MuPDF reads text through the file's own ToUnicode tables, as search and copy tools do,
        # so it decides whether a letter survived (Ghostscript's own reader is not used: it can
        # misread both files the same way).
        before, after = mupdf.all_text(src), mupdf.all_text(out)
        if before != after:
            lost = Counter(_letters(before, fold=True)) - Counter(_letters(after, fold=True))
            gained = Counter(_letters(after, fold=True)) - Counter(_letters(before, fold=True))
            if lost or gained:
                report.ok = False
                warnings.append(
                    "Text changed: "
                    + _describe(lost, gained)
                    + ". Copying or searching this PDF/A would give wrong letters."
                )
                if p.level == "1b" and lost and not gained:
                    warnings.append(
                        "PDF/A-1b does not allow transparency, so such pages are turned into "
                        "pictures and their text can no longer be selected. Use level 2b instead."
                    )
            elif _letters(before) != _letters(after):
                warnings.append(
                    "Ligatures such as fi and fl are now stored as single characters, so a search "
                    "for words containing them may miss them. The text looks the same."
                )
            elif _letters(before) == _letters(after) and " ".join(before.split()) != " ".join(
                after.split()
            ):
                warnings.append(
                    "All characters are kept, but the reading order of some text (for example "
                    "subscripts) differs from the original."
                )
            else:
                warnings.append(
                    "The text is intact, but some readers may copy or search it with odd spacing."
                )
        report.details["level"] = p.level
        report.details["validated"] = verapdf.available()
        if verapdf.available():
            verdict = verapdf.validate(out, p.level)
            report.details["compliant"] = verdict.compliant
            if not verdict.compliant:
                report.ok = False
                warnings.append(
                    f"The result does not meet PDF/A-{p.level} ({verdict.failed_checks} problem(s)): "
                    + "; ".join(verdict.failed_rules[:3])
                )
        else:
            report.ok = False
            warnings.append(
                "The result could not be checked against the PDF/A standard on this server."
            )
        return report
