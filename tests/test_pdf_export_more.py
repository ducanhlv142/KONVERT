"""PDF → Excel, PowerPoint, SVG, WebP, TIFF; comic books → PDF."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import numpy as np
import openpyxl
import pymupdf
import pytest
from PIL import Image
from pptx import Presentation

from core.adapters import mupdf
from core.detect import detect
from core.errors import OperationFailed, ValidationFailed
from plugins.ebook.comics import natural
from tests.pdfkit import make_pdf
from tests.test_pdf_ops import run

ROWS = [
    ["Mã", "Tên hàng", "Số lượng", "Đơn giá", "Ghi chú"],
    ["007", "Phở bò tái", "12", "45.000", "=1+1"],
    ["010", "Bún chả Hà Nội", "7", "8.25", "nhiều ớt"],
    ["100", "Chè đậu xanh", "-3", "1500", "trả lại"],
]


def _table_pdf(path: Path, lines: bool = True, pages: int = 1) -> Path:
    font = mupdf.find_font()
    assert font
    doc = pymupdf.open()
    for _ in range(pages):
        page = doc.new_page()
        page.insert_font(fontname="vi", fontfile=str(font))
        page.insert_text((72, 60), "Hoá đơn tháng năm", fontname="vi", fontsize=14)
        for r, row in enumerate(ROWS):
            for c, text in enumerate(row):
                box = pymupdf.Rect(60 + c * 98, 100 + r * 26, 158 + c * 98, 126 + r * 26)
                if lines:
                    page.draw_rect(box, width=0.7)
                page.insert_text((box.x0 + 5, box.y1 - 8), text, fontname="vi", fontsize=10)
    doc.save(path)
    return path


def _grid(sheet) -> list[list[object]]:  # type: ignore[no-untyped-def]
    return [list(r) for r in sheet.iter_rows(values_only=True)]


def test_table_to_excel(tmp_path: Path) -> None:
    src = _table_pdf(tmp_path / "hoá đơn.pdf", pages=2)
    (out,), report = run("pdf.to_xlsx", [src], {}, tmp_path / "a")
    assert out.name == "hoá đơn.xlsx" and report.ok and report.details["tables"] == 2, report
    book = openpyxl.load_workbook(out)
    assert book.sheetnames == ["Page 1 - 1", "Page 2 - 2"]
    expected = [
        ROWS[0],
        ["007", "Phở bò tái", 12, "45.000", "=1+1"],  # codes and 45.000 stay as written
        ["010", "Bún chả Hà Nội", 7, 8.25, "nhiều ớt"],
        ["100", "Chè đậu xanh", -3, 1500, "trả lại"],
    ]
    expected[3][0] = 100
    for sheet in book:
        assert _grid(sheet) == expected
        assert sheet["E2"].data_type == "s"
    (out,), _ = run("pdf.to_xlsx", [src], {"sheets": "one", "pages": "1-2"}, tmp_path / "b")
    grid = _grid(openpyxl.load_workbook(out).active)
    assert grid == [*expected, [None] * 5, *expected]


def test_table_without_borders(tmp_path: Path) -> None:
    src = _table_pdf(tmp_path / "a.pdf", lines=False)
    with pytest.raises(ValidationFailed, match="No tables"):
        run("pdf.to_xlsx", [src], {}, tmp_path / "a")
    (out,), _ = run("pdf.to_xlsx", [src], {"borders": "text"}, tmp_path / "b")
    text = " ".join(str(v) for row in _grid(openpyxl.load_workbook(out).active) for v in row if v)
    assert all(word in text for word in ("Phở bò tái", "Bún chả Hà Nội", "45.000", "trả lại"))


def _pixels(im: Image.Image, size: tuple[int, int]) -> np.ndarray:
    return np.asarray(im.convert("L").resize(size), dtype=float)


@pytest.mark.parametrize("fmt", ["webp", "tiff", "svg"])
def test_pages_as_other_pictures(tmp_path: Path, fmt: str) -> None:
    src = make_pdf(tmp_path / "a.pdf", 2, fonts=True)
    (png, _), _ = run("pdf.to_images", [src], {"dpi": 96}, tmp_path / "p")
    outs, report = run("pdf.to_images", [src], {"format": fmt, "dpi": 96}, tmp_path / "x")
    assert [o.name for o in outs] == [f"a_p001.{fmt}", f"a_p002.{fmt}"] and report.ok
    assert detect(outs[0], outs[0].name).extension == fmt
    data = mupdf.render_svg_png(outs[0], 96) if fmt == "svg" else outs[0].read_bytes()
    reference = Image.open(png)
    made = Image.open(io.BytesIO(data))
    if fmt == "svg":
        white = Image.new("RGBA", made.size, "white")
        made = Image.alpha_composite(white, made.convert("RGBA"))
        assert "<text" not in outs[0].read_text(encoding="utf-8")
    size = (reference.width // 4, reference.height // 4)
    assert np.abs(_pixels(reference, size) - _pixels(made, size)).mean() < 1.5


def test_slides_look_like_the_pages(tmp_path: Path) -> None:
    src = make_pdf(tmp_path / "a.pdf", 3, fonts=True)
    (out,), report = run("pdf.to_pptx", [src], {"pages": "1-2", "dpi": 96}, tmp_path)
    assert report.ok and report.details["slides"] == 2
    deck = Presentation(str(out))
    with mupdf.open_doc(src) as doc:
        page = doc[0].rect
        want = Image.open(io.BytesIO(doc[0].get_pixmap(dpi=96).tobytes("png")))
    assert abs(deck.slide_width / deck.slide_height - page.width / page.height) < 0.001
    (picture,) = deck.slides[0].shapes
    assert picture.width == deck.slide_width and picture.left == 0
    got = Image.open(io.BytesIO(picture.image.blob))
    assert np.array_equal(np.asarray(got.convert("RGB")), np.asarray(want.convert("RGB")))


def _comic(path: Path, names: list[str]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for i, name in enumerate(names):
            buf = io.BytesIO()
            Image.new("RGB", (60, 90), (0, 20 * i, 0)).save(buf, "PNG")
            zf.writestr(name, buf.getvalue())
        zf.writestr("ComicInfo.xml", "<x/>")
        zf.writestr("__MACOSX/._trang 1.png", b"junk")
    return path


def test_comic_to_pdf_in_reading_order(tmp_path: Path) -> None:
    src = _comic(tmp_path / "truyện.cbz", ["trang 10.png", "trang 2.png", "trang 1.png"])
    found = detect(src, src.name)
    assert found.mime == "application/vnd.comicbook+zip" and not found.extension_mismatch
    (out,), report = run("ebook.comic_to_pdf", [src], {}, tmp_path)
    assert report.ok and report.details["pages"] == 3
    with pymupdf.open(out) as doc:
        greens = [p.get_pixmap().pixel(5, 5)[1] for p in doc]
    assert greens == [40, 20, 0]  # pages 1, 2, 10
    assert natural("a10b") > natural("a9b")


def test_comic_without_pictures_or_damaged(tmp_path: Path) -> None:
    with pytest.raises(ValidationFailed, match="no pictures"):
        run("ebook.comic_to_pdf", [_comic(tmp_path / "a.cbz", [])], {}, tmp_path)
    bad = tmp_path / "b.cbr"
    bad.write_bytes(b"Rar!\x1a\x07\x00" + b"x" * 100)
    assert detect(bad, bad.name).mime == "application/vnd.comicbook-rar"
    with pytest.raises(OperationFailed):
        run("ebook.comic_to_pdf", [bad], {}, tmp_path / "b")
