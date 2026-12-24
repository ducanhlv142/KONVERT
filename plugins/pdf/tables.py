"""PDF → Excel (tables) and PowerPoint (pages as pictures)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, ClassVar, Literal

import openpyxl
from openpyxl.utils import get_column_letter
from pptx import Presentation
from pptx.util import Pt
from pydantic import BaseModel, Field

from core.adapters import mupdf, officetext
from core.errors import ValidationFailed
from core.pagespec import parse_pages
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation
from plugins.pdf.common import PDF, ensure_limit, page_count, stem

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_INT = re.compile(r"-?(0|[1-9]\d{0,14})")
_DECIMAL = re.compile(r"-?(0|[1-9]\d{0,11})\.(\d{1,2}|\d{4,8})")  # 1.500 can mean 1500


class ToExcelParams(BaseModel):
    pages: str = Field("all", title="Pages (e.g. 1-3,5 or all)")
    borders: Literal["lines", "text"] = Field(
        "lines", title="How the tables look",
        description="lines = drawn borders; text = no borders, columns are guessed from the gaps.",
    )  # fmt: skip
    sheets: Literal["per table", "one"] = Field("per table", title="Sheets")


Grid = list[list[str]]


def find_tables(src: Path, p: ToExcelParams) -> list[tuple[int, Grid, str]]:
    """(page number, cells, all words inside the table's area) of every table."""
    found = []
    with mupdf.open_doc(src) as doc:
        for index in parse_pages(p.pages, page_count(src)):
            page = doc[index]
            for table in page.find_tables(strategy=p.borders).tables:
                grid = [[_clean(c) for c in row] for row in table.extract()]
                if len(grid) > 1 and max(len(r) for r in grid) > 1 and any(map(any, grid)):
                    found.append((index + 1, grid, _clean(page.get_text(clip=table.bbox))))
    return found


def _clean(cell: str | None) -> str:
    # Many fonts share one glyph for "-" and the invisible soft hyphen; what is drawn is a "-".
    return _CONTROL.sub("", cell or "").replace("\u00ad", "-").strip()


def _value(text: str) -> Any:
    if _INT.fullmatch(text):
        return int(text)
    return float(text) if _DECIMAL.fullmatch(text) else text


@register_operation
class ToExcel(BaseOperation):
    id: ClassVar[str] = "pdf.to_xlsx"
    title: ClassVar[str] = "PDF tables to Excel"
    title_vi: ClassVar[str] = "Bảng trong PDF sang Excel"
    group: ClassVar[str] = "pdf"
    input_types: ClassVar[list[str]] = [PDF]
    output_types: ClassVar[list[str]] = [XLSX]
    params_schema: ClassVar[type[BaseModel]] = ToExcelParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = ToExcelParams.model_validate(params)
        tables = find_tables(inputs[0], p)
        if not tables:
            raise ValidationFailed(
                "No tables were found. Try the other setting for borders; "
                "a scanned PDF needs text recognition (OCR) first."
            )
        book = openpyxl.Workbook()
        sheet: Any = book.active
        sheet.title = "Tables"
        at = 0  # last row written on the current sheet
        for number, (page, grid, _) in enumerate(tables, 1):
            if p.sheets == "per table":
                sheet = sheet if number == 1 else book.create_sheet()
                sheet.title = f"Page {page} - {number}"
                at = 0
            elif number > 1:
                at += 1  # an empty row between two tables
            for row in grid:
                at += 1
                for column, text in enumerate(row, 1):
                    if text:
                        cell = sheet.cell(at, column)
                        cell.value = _value(text)
                        if isinstance(cell.value, str):
                            cell.data_type = "s"  # never a formula
        for sheet in book.worksheets:
            for i, column in enumerate(sheet.iter_cols(values_only=True), 1):
                longest = max(len(line) for v in column for line in str(v or "").split("\n"))
                sheet.column_dimensions[get_column_letter(i)].width = min(60, longest + 2)
        out = ctx.output_dir / f"{stem(inputs[0])}.xlsx"
        book.save(out)
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        tables = find_tables(inputs[0], ToExcelParams.model_validate(params))
        book = openpyxl.load_workbook(outputs[0], read_only=True)
        cells = [str(v) for s in book for r in s.iter_rows(values_only=True) for v in r if v]
        book.close()
        ratio, examples = officetext.missing_ratio(
            " ".join(words for _, _, words in tables), " ".join(cells)
        )
        report = FidelityReport(details={"tables": len(tables), "words_missing": round(ratio, 4)})
        if ratio > 0.02:
            report.ok = False
            report.warnings.append(
                f"{ratio:.0%} of the words in the tables are missing or broken "
                f"({', '.join(examples)}). Check the result."
            )
        return report


class ToSlidesParams(BaseModel):
    pages: str = Field("all", title="Pages (e.g. 1-3,5 or all)")
    dpi: int = Field(200, ge=72, le=400, title="Resolution (DPI)")


@register_operation
class ToSlides(BaseOperation):
    """Every page as one picture: looks exactly like the PDF, but the text cannot be edited."""

    id: ClassVar[str] = "pdf.to_pptx"
    title: ClassVar[str] = "PDF to PowerPoint (pages as pictures)"
    title_vi: ClassVar[str] = "PDF sang PowerPoint (mỗi trang là một ảnh)"
    group: ClassVar[str] = "pdf"
    input_types: ClassVar[list[str]] = [PDF]
    output_types: ClassVar[list[str]] = [PPTX]
    params_schema: ClassVar[type[BaseModel]] = ToSlidesParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = ToSlidesParams.model_validate(params)
        src = inputs[0]
        indexes = parse_pages(p.pages, page_count(src))
        ensure_limit(len(indexes))
        folder = ctx.work_dir / "pages"
        folder.mkdir(parents=True, exist_ok=True)
        pictures = mupdf.pdf_to_images(src, folder, "page", indexes, "png", p.dpi)
        with mupdf.open_doc(src) as doc:
            sizes = [(doc[i].rect.width, doc[i].rect.height) for i in indexes]
        deck = Presentation()
        width, height = sizes[0]
        # PowerPoint allows 1 to 56 inches; the proportions stay.
        factor = min(1.0, 4032 / max(width, height)) * max(1.0, 72 / min(width, height))
        deck.slide_width, deck.slide_height = Pt(width * factor), Pt(height * factor)
        for picture, (w, h) in zip(pictures, sizes, strict=True):
            slide = deck.slides.add_slide(deck.slide_layouts[6])  # empty layout
            fit = min(deck.slide_width / w, deck.slide_height / h)
            left, top = (deck.slide_width - w * fit) / 2, (deck.slide_height - h * fit) / 2
            slide.shapes.add_picture(str(picture), int(left), int(top), int(w * fit), int(h * fit))
        out = ctx.output_dir / f"{stem(src)}.pptx"
        deck.save(str(out))
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        p = ToSlidesParams.model_validate(params)
        want = len(parse_pages(p.pages, page_count(inputs[0])))
        got = len(Presentation(str(outputs[0])).slides)
        return FidelityReport(
            ok=got == want,
            warnings=[] if got == want else ["Some pages are missing."],
            details={"slides": got},
        )
