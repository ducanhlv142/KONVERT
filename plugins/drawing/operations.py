"""Drawings and layouts of design programs, printed pages (XPS) and vector pictures to PDF,
pictures or SVG."""

from __future__ import annotations

import re
import shutil
import threading
import zipfile
from pathlib import Path
from typing import ClassVar, Literal

from lxml import etree
from pydantic import BaseModel, Field

from core.adapters import mupdf, officetext, soffice
from core.detect import detect
from core.errors import ValidationFailed
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation
from plugins.drawing import pictures

# Extension that LibreOffice expects, by detected type.
OFFICE = {"cdr", "cmx", "vsd", "vsdx", "pub", "pmd", "odg", "fodg", "wpg", "emf", "wmf"}
PACKED = {"emz": "emf", "wmz": "wmf", "svgz": "svg"}
INPUTS = [
    "application/vnd.corel-draw", "image/x-cmx", "application/vnd.visio",
    "application/vnd.ms-visio.drawing", "application/vnd.ms-publisher",
    "application/vnd.pagemaker", "application/vnd.oasis.opendocument.graphics",
    "application/vnd.oasis.opendocument.graphics-flat-xml", "application/vnd.ms-xpsdocument",
    "image/svg+xml", "image/svg+xml-compressed", "image/emf", "image/wmf", "image/x-emz",
    "image/x-wmz", "image/x-wpg",
]  # fmt: skip
_MAX_PAGES = 500

# Findings of `run` for `validate_output` (same process, one after the other).
_results: dict[str, tuple[dict[str, object], list[str]]] = {}
_lock = threading.Lock()


class DrawingParams(BaseModel):
    target: Literal["pdf", "png", "jpg", "webp", "tiff", "svg"] = Field(
        "pdf",
        title="Convert to",
        description="pdf and svg stay sharp at any size. Pictures and svg: one file per page.",
        json_schema_extra={"not_from": {"svg": ["svg"]}},
    )
    dpi: int = Field(
        150,
        ge=36,
        le=600,
        title="Resolution (DPI)",
        json_schema_extra={"show_if": {"target": ["png", "jpg", "webp", "tiff"]}},
    )


@register_operation
class ConvertDrawing(BaseOperation):
    id: ClassVar[str] = "drawing.convert"
    title: ClassVar[str] = "Convert drawings (CorelDRAW, Visio, Publisher, XPS, SVG…)"
    title_vi: ClassVar[str] = "Chuyển bản vẽ (CorelDRAW, Visio, Publisher, XPS, SVG…)"
    group: ClassVar[str] = "drawing"
    input_types: ClassVar[list[str]] = INPUTS
    output_types: ClassVar[list[str]] = [
        "application/pdf", "image/png", "image/jpeg", "image/webp", "image/tiff", "image/svg+xml",
    ]  # fmt: skip
    params_schema: ClassVar[type[BaseModel]] = DrawingParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = DrawingParams.model_validate(params)
        src, stem = inputs[0], inputs[0].stem or "drawing"
        kind = detect(src, src.name).extension
        if kind in PACKED:
            unpacked = pictures.unpack(src, ctx.work_dir / f"unpacked.{PACKED[kind]}")
            found = detect(unpacked, unpacked.name)
            kind = found.extension
            if kind not in PACKED.values() or found.confidence != "high":
                raise ValidationFailed(f"“{src.name}” is not a supported drawing.")
            src = unpacked
        ctx.progress(0.1, "Drawing")
        pdf = self._to_pdf(src, kind, ctx.work_dir)
        details, warnings = _look(src, kind, pdf)
        ctx.progress(0.7, "Writing")
        if p.target == "pdf":
            outputs = [ctx.output_dir / f"{stem}.pdf"]
            shutil.move(pdf, outputs[0])
        else:
            count = int(str(details["pages"]))
            if count > _MAX_PAGES:
                raise ValidationFailed(f"Too many pages (limit {_MAX_PAGES}).")
            outputs = mupdf.pdf_to_images(
                pdf, ctx.output_dir, stem, list(range(count)), p.target, p.dpi
            )
            if count == 1:
                outputs = [outputs[0].replace(ctx.output_dir / f"{stem}.{p.target}")]
        with _lock:
            _results[str(outputs[0])] = (details, warnings)
        return outputs

    @staticmethod
    def _to_pdf(src: Path, kind: str, work: Path) -> Path:
        if kind in ("svg", "xps"):
            out = work / "drawing.pdf"
            mupdf.vector_to_pdf(src, kind, out)
            return out
        if kind not in OFFICE:
            raise ValidationFailed(f"“{src.name}” is not a supported drawing.")
        page = work / "page.fodg"
        if kind in ("emf", "wmf"):
            if pictures.page_around(src, page):
                return soffice.convert(page, "fodg", "pdf", work / "pdf", work, "Draw")
            pdf = soffice.convert(src, kind, "pdf", work / "pdf", work, "Draw")
            mupdf.crop_to_content(pdf)
            return pdf
        return soffice.convert(src, kind, "pdf", work / "pdf", work, "Draw")

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        with _lock:
            stored = _results.pop(str(outputs[0]), None)
        if stored is None:
            return FidelityReport(ok=False, warnings=["Drawing details are missing."])
        details, warnings = stored
        return FidelityReport(ok=not warnings, warnings=warnings, details=details)


def _look(src: Path, kind: str, pdf: Path) -> tuple[dict[str, object], list[str]]:
    """What the PDF holds, compared with the source where its text can be read directly."""
    warnings: list[str] = []
    with mupdf.open_doc(pdf) as doc:
        first = doc[0].rect
        text = " ".join(page.get_text() for page in doc)
        empty = all(mupdf.content_box(page) is None for page in doc)
        details: dict[str, object] = {
            "pages": doc.page_count,
            "size_mm": [round(first.width / 72 * 25.4, 1), round(first.height / 72 * 25.4, 1)],
        }
    if empty:
        warnings.append("The result is empty. Nothing in this drawing could be read.")
    expected = _source_text(src, kind)
    if expected is not None and not empty:
        ratio, examples = officetext.missing_ratio(expected, text)
        details["missing_words_ratio"] = round(ratio, 4)
        if ratio > 0.05:
            warnings.append(
                f"{ratio:.0%} of the words in the source are missing or broken in the PDF "
                f"(e.g. {', '.join(examples)})."
            )
    return details, warnings


def _source_text(src: Path, kind: str) -> str | None:
    """The words of Visio (2013 and later) and OpenDocument drawings."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=True)
    try:
        if kind == "fodg":
            roots = [etree.fromstring(src.read_bytes(), parser).find(".//{*}drawing")]
        elif kind in ("odg", "vsdx"):
            with zipfile.ZipFile(src) as package:
                parts = [
                    n for n in package.namelist()
                    if n == "content.xml" or re.fullmatch(r"visio/pages/page\d+\.xml", n)
                ]  # fmt: skip
                roots = [etree.fromstring(package.read(n), parser) for n in parts]
        else:
            return None
    except (zipfile.BadZipFile, etree.XMLSyntaxError, KeyError, RuntimeError):
        return None
    own = "{*}Text" if kind == "vsdx" else "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}p"
    texts = [t for root in roots if root is not None for t in root.iter(own)]
    return " ".join("".join(t.itertext()) for t in texts)
