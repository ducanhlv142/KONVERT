"""Helpers shared by PDF operations."""

from __future__ import annotations

from pathlib import Path

from core.adapters import mupdf, qpdf
from core.errors import OperationFailed
from core.registry import FidelityReport

PDF = "application/pdf"


def stem(path: Path) -> str:
    return path.stem or "document"


def page_count(path: Path) -> int:
    with qpdf.open_pdf(path) as pdf:
        return len(pdf.pages)


def check_outputs(
    outputs: list[Path], expected_pages: list[int], compare_text_with: Path | None = None
) -> FidelityReport:
    """Verify page counts (and, for content-preserving ops, extracted text) of the outputs."""
    warnings: list[str] = []
    details: dict[str, object] = {}
    for out, expected in zip(outputs, expected_pages, strict=True):
        got = page_count(out)
        if got != expected:
            warnings.append(f"{out.name}: expected {expected} page(s), found {got}.")
    if compare_text_with is not None and len(outputs) == 1:
        before, after = mupdf.extract_text(compare_text_with), mupdf.extract_text(outputs[0])
        details["text_preserved"] = before == after
        if before != after:
            warnings.append("Extracted text differs from the original.")
    return FidelityReport(ok=not warnings, warnings=warnings, details=details)


def ensure_limit(count: int) -> None:
    from core.config import get_settings

    if count > get_settings().max_output_files:
        raise OperationFailed(
            f"This would create too many files (limit {get_settings().max_output_files})."
        )
