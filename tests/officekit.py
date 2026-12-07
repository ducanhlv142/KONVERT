"""Builders for Office test documents with Vietnamese content."""

from __future__ import annotations

from pathlib import Path

VI_PARAS = [
    "Công ty TNHH Phát triển Đà Nẵng – Nguyễn Thị Thu Hương",
    "Cộng hòa xã hội chủ nghĩa Việt Nam, Độc lập – Tự do – Hạnh phúc",
    "Thành phố Hồ Chí Minh, ngày 05 tháng 12 năm 2026",
]


def make_docx(path: Path, font: str | None = None, grid: bool = False) -> Path:
    import docx
    from docx.shared import Pt

    doc = docx.Document()
    if font:
        doc.styles["Normal"].font.name = font
        doc.styles["Normal"].font.size = Pt(12)
    doc.add_heading("Báo cáo tài chính Việt Nam", 1)
    for text in VI_PARAS:
        doc.add_paragraph(text)
    table = doc.add_table(rows=3, cols=2, style="Table Grid" if grid else None)
    for r, (a, b) in enumerate(
        [("Khoản mục", "Số tiền"), ("Doanh thu", "1.250.000"), ("Chi phí quản lý", "320.000")]
    ):
        table.cell(r, 0).text, table.cell(r, 1).text = a, b
    doc.save(path)
    return path


def make_xlsx(path: Path) -> Path:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Doanh thu"
    ws.append(["Sản phẩm", "Số lượng", "Đơn giá"])
    ws.append(["Phở bò Hà Nội", 12, 55000])
    ws.append(["Bún chả", 8, 45000])
    ws.column_dimensions["A"].width = 26  # Excel clips text that overflows into a filled neighbour
    ws2 = wb.create_sheet("Chi phí")
    ws2.append(["Hạng mục", "Thành tiền"])
    ws2.append(["Nguyên liệu", 4500000])
    ws2.column_dimensions["A"].width = 26
    wb.save(path)
    return path


def make_pptx(path: Path) -> Path:
    from pptx import Presentation

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "Kế hoạch kinh doanh năm 2027"
    slide.placeholders[1].text = "Mở rộng thị trường Đà Nẵng và Hà Nội"
    slide2 = prs.slides.add_slide(prs.slide_layouts[1])
    slide2.shapes.title.text = "Nguồn nhân lực"
    slide2.placeholders[1].text = "Tuyển dụng thêm kỹ sư và chuyên viên"
    prs.save(path)
    return path
