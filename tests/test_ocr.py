"""OCR plugin. Engine tests need Tesseract with the Vietnamese model; they are skipped otherwise."""

from __future__ import annotations

import difflib
import time
import unicodedata
from pathlib import Path

import pymupdf
import pytest
from PIL import Image, ImageDraw, ImageFont

from core.adapters import mupdf, tesseract
from core.config import get_settings
from core.errors import OperationFailed
from plugins.ocr import engine
from tests.test_pdf_ops import run

LINES = [
    "Cộng hòa Xã hội Chủ nghĩa Việt Nam",
    "Độc lập - Tự do - Hạnh phúc",
    "Hợp đồng số 15 ký ngày 07 tháng 12 năm 2026.",
    "Người thuê nhà phải trả tiền đúng hạn.",
    "Thủ tướng Chính phủ phê duyệt nghị quyết.",
]
TRUTH = " ".join(LINES)

has_vie = tesseract.available() and {"vie", "osd"} <= tesseract.languages()
needs_tesseract = pytest.mark.skipif(not has_vie, reason="Tesseract with vie+osd not installed")


# --- builders --------------------------------------------------------------------------------------
def text_image(lines: list[str] = LINES, rotate: int = 0, dpi: int = 300) -> Image.Image:
    """A white A5-ish page at 300 dpi with 12 pt-ish black text (what a scanner produces)."""
    font_path = mupdf.find_font()
    assert font_path is not None, "a Unicode TTF is needed to draw Vietnamese test text"
    font = ImageFont.truetype(str(font_path), 50)
    im = Image.new("L", (1750, 140 + 100 * len(lines)), 255)
    draw = ImageDraw.Draw(im)
    for i, line in enumerate(lines):
        draw.text((100, 80 + i * 100), line, font=font, fill=0)
    if rotate:
        im = im.rotate(-rotate, expand=True)  # clockwise
    im.info["dpi"] = (dpi, dpi)
    return im


def scan_pdf(path: Path, pages: list[Image.Image], page_rotation: int = 0) -> Path:
    """PDF whose pages are just the given images (a scan without text)."""
    doc = pymupdf.open()
    for n, im in enumerate(pages):
        img = path.parent / f"{path.stem}_{n}.png"
        im.save(img, dpi=(300, 300))
        w, h = im.width * 72 / 300, im.height * 72 / 300
        page = doc.new_page(width=w, height=h)
        page.insert_image(page.rect, filename=str(img))
        if page_rotation:
            page.set_rotation(page_rotation)
    doc.save(path)
    doc.close()
    return path


def flat(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, flat(a), flat(b)).ratio()


def pdf_text(path: Path) -> list[str]:
    with pymupdf.open(path) as doc:
        return [page.get_text() for page in doc]


# --- pure helpers (no engine) ----------------------------------------------------------------------
def test_tsv_confidences_and_normalize() -> None:
    tsv = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
        "1\t1\t0\t0\t0\t0\t0\t0\t100\t100\t-1\t\n"
        "5\t1\t1\t1\t1\t1\t10\t10\t20\t10\t96.5\tViệt\n"
        "5\t1\t1\t1\t1\t2\t40\t10\t20\t10\t80\tNam\n"
        "5\t1\t1\t1\t1\t3\t70\t10\t20\t10\t95\t \n"
    )
    assert tesseract._parse_tsv(tsv) == [96.5, 80.0]
    decomposed = unicodedata.normalize("NFD", "Nguyễn\fVăn  \n")
    assert tesseract.normalize(decomposed) == "NguyễnVăn"


def test_choose_dpi() -> None:
    assert engine.choose_dpi(None, "auto") == 300
    assert engine.choose_dpi(72, "auto") == 150
    assert engine.choose_dpi(300, "auto") == 300
    assert engine.choose_dpi(1200, "auto") == 400
    assert engine.choose_dpi(300, "600") == 600


def test_page_text_kind(tmp_path: Path) -> None:
    doc = pymupdf.open()
    visible = doc.new_page()
    visible.insert_text((72, 72), "Hello visible")
    hidden = doc.new_page()
    hidden.insert_text((72, 72), "Hello hidden", render_mode=3)
    doc.new_page()
    assert [mupdf.page_text_kind(p) for p in doc] == ["visible", "invisible", "none"]


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_strip_text_on_rotated_cropped_page(rotation: int) -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=500)
    page.set_cropbox(pymupdf.Rect(70, 40, 270, 440))
    for point in ((5, 15), (150, 395), (5, 395), (150, 15)):  # the four corners
        page.insert_text(point, "old", render_mode=3)
    page.set_rotation(rotation)
    mupdf.strip_text(page)
    assert page.get_text().strip() == "" and page.rotation == rotation


def test_operations_are_registered() -> None:
    from core.registry import get_registry, load_plugins

    load_plugins()
    ids = {op.id for op in get_registry().all()}
    assert {"ocr.pdf", "ocr.images_to_pdf", "ocr.to_text"} <= ids


def test_missing_tesseract_is_a_clear_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "tesseract_cmd", str(tmp_path / "no-such-tesseract"))
    src = scan_pdf(tmp_path / "scan.pdf", [Image.new("L", (300, 300), 255)])
    with pytest.raises(OperationFailed, match="Tesseract is not installed"):
        run("ocr.pdf", [src], {}, tmp_path)


def test_failed_page_cancels_the_queued_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[str] = []

    def boom(image: Path, *_args: object) -> None:
        started.append(image.name)
        time.sleep(0.2)
        raise OperationFailed("page failed")

    monkeypatch.setattr(get_settings(), "ocr_workers", 1)
    monkeypatch.setattr(tesseract, "require", lambda _langs: "tesseract")
    monkeypatch.setattr(engine, "_recognise", boom)
    src = scan_pdf(tmp_path / "many.pdf", [Image.new("L", (300, 300), 255)] * 8)
    with pytest.raises(OperationFailed, match="page failed"):
        engine.ocr_pdf(src, tmp_path / "out.pdf", tmp_path / "work", language="vie")
    assert len(started) <= 2, started


# --- engine ----------------------------------------------------------------------------------------
@needs_tesseract
def test_scan_becomes_searchable_vietnamese(tmp_path: Path) -> None:
    src = scan_pdf(tmp_path / "scan.pdf", [text_image(), text_image(LINES[::-1])])
    with pymupdf.open(src) as doc:
        original_image = doc.extract_image(doc[0].get_images()[0][0])["image"]
    (out,), report = run("ocr.pdf", [src], {"language": "vie"}, tmp_path)
    texts = pdf_text(out)
    assert len(texts) == 2
    assert similarity(texts[0], TRUTH) > 0.95, texts[0]
    assert similarity(texts[1], " ".join(LINES[::-1])) > 0.95, texts[1]
    assert report.ok, report
    assert report.details["pages_ocr"] == 2 and report.details["text_layer_missing_ratio"] == 0
    assert report.details["mean_confidence"] > 80
    # Fidelity first: the scanned image itself is carried over byte for byte.
    with pymupdf.open(out) as doc:
        assert doc.extract_image(doc[0].get_images()[0][0])["image"] == original_image
        # The text sits where the picture shows it: the first word is in the top-left area.
        first = sorted(doc[0].get_text("words"), key=lambda w: (round(w[1]), w[0]))[0]
        assert first[4] == "Cộng" and first[0] < doc[0].rect.width * 0.2


@needs_tesseract
def test_text_layer_positions_on_rotated_page(tmp_path: Path) -> None:
    # Content stored sideways and shown upright through /Rotate 90 (common for landscape scans).
    sideways = text_image(rotate=270)
    src = scan_pdf(tmp_path / "rot.pdf", [sideways], page_rotation=90)
    (out,), report = run("ocr.pdf", [src], {"auto_rotate": False}, tmp_path)
    with pymupdf.open(out) as doc:
        page = doc[0]
        assert page.rotation == 90
        assert similarity(page.get_text(), TRUTH) > 0.95
        # get_text("words") reports unrotated coordinates; map to what the reader sees.
        words = [(pymupdf.Rect(w[:4]) * page.rotation_matrix, w[4]) for w in page.get_text("words")]
        first = min(words, key=lambda w: (round(w[0].y0 / 20), w[0].x0))
        assert first[1] == "Cộng", first
    assert report.ok, report


def visible_words(path: Path) -> list[tuple[str, pymupdf.Rect]]:
    """Words of page 1 with their boxes as the reader sees them (rotation applied), sorted."""
    with pymupdf.open(path) as doc:
        page = doc[0]
        words = [(w[4], pymupdf.Rect(w[:4]) * page.rotation_matrix) for w in page.get_text("words")]
    return sorted(words, key=lambda w: (w[0], round(w[1].y0), w[1].x0))


def assert_same_boxes(got: Path, expected: Path, tolerance: float = 4.0) -> None:
    a, b = visible_words(got), visible_words(expected)
    assert [w for w, _ in a] == [w for w, _ in b]
    for (word, box), (_, ref) in zip(a, b, strict=True):
        assert max(abs(x - y) for x, y in zip(box, ref, strict=True)) < tolerance, (word, box, ref)


@needs_tesseract
@pytest.mark.parametrize("angle", [90, 180, 270])
def test_text_boxes_match_upright_scan_at_every_rotation(tmp_path: Path, angle: int) -> None:
    upright = scan_pdf(tmp_path / "up.pdf", [text_image()])
    (ref,), _ = run("ocr.pdf", [upright], {}, tmp_path / "ref")
    # Stored sideways and shown upright by the PDF's own /Rotate.
    stored = scan_pdf(tmp_path / "r.pdf", [text_image(rotate=(360 - angle) % 360)], angle)
    (out,), _ = run("ocr.pdf", [stored], {"auto_rotate": False}, tmp_path / "rotate")
    assert_same_boxes(out, ref)
    # Scanned sideways without /Rotate: auto-rotation turns the page and the text follows.
    crooked = scan_pdf(tmp_path / "c.pdf", [text_image(rotate=angle)])
    (out,), report = run("ocr.pdf", [crooked], {}, tmp_path / "auto")
    assert report.details["rotated_pages"] == [1]
    assert_same_boxes(out, ref)


@needs_tesseract
@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_text_boxes_on_cropped_page(tmp_path: Path, rotation: int) -> None:
    src = scan_pdf(tmp_path / "s.pdf", [text_image(rotate=(360 - rotation) % 360)], rotation)
    (ref,), _ = run("ocr.pdf", [src], {"auto_rotate": False}, tmp_path / "ref")
    # Same page, but the scan sits inside a larger MediaBox and a CropBox cuts it out.
    with pymupdf.open(src) as doc:
        page = doc[0]
        width, height = page.mediabox.width, page.mediabox.height
        big = pymupdf.open()
        outer = big.new_page(width=width + 100, height=height + 60)
        outer.insert_image(
            pymupdf.Rect(70, 40, 70 + width, 40 + height),
            stream=doc.extract_image(page.get_images()[0][0])["image"],
        )
        outer.set_cropbox(pymupdf.Rect(70, 40, 70 + width, 40 + height))
        outer.set_rotation(rotation)
        big.save(tmp_path / "crop.pdf")
    (out,), _ = run("ocr.pdf", [tmp_path / "crop.pdf"], {"auto_rotate": False}, tmp_path / "crop")
    assert_same_boxes(out, ref)


@needs_tesseract
def test_auto_rotate_turns_upside_down_page(tmp_path: Path) -> None:
    src = scan_pdf(tmp_path / "upside.pdf", [text_image(rotate=180)])
    (out,), report = run("ocr.pdf", [src], {}, tmp_path)
    with pymupdf.open(out) as doc:
        assert doc[0].rotation == 180
        assert similarity(doc[0].get_text(), TRUTH) > 0.95
    assert report.details["rotated_pages"] == [1]


@needs_tesseract
def test_pages_with_text_are_kept_and_old_layer_redone(tmp_path: Path) -> None:
    src = scan_pdf(tmp_path / "mixed.pdf", [text_image(), text_image()])
    with pymupdf.open(src) as doc:
        font = {"fontname": "vi", "fontfile": str(mupdf.find_font())}
        doc.new_page(0).insert_text((72, 72), "Trang có chữ thật", **font)  # born-digital page
        doc[2].insert_text((20, 20), "rác OCR cũ", render_mode=3, **font)  # stale invisible layer
        doc.save(tmp_path / "mixed2.pdf")
    src = tmp_path / "mixed2.pdf"

    (kept,), rep = run("ocr.pdf", [src], {"mode": "skip"}, tmp_path / "skip")
    texts = pdf_text(kept)
    assert "Trang có chữ thật" in flat(texts[0]) and "rác OCR cũ" in flat(texts[2])
    assert rep.details["pages_ocr"] == 1 and rep.details["pages_skipped"] == 2

    (redone,), rep = run("ocr.pdf", [src], {"mode": "redo"}, tmp_path / "redo")
    texts = pdf_text(redone)
    assert "Trang có chữ thật" in flat(texts[0])
    assert "rác" not in texts[2] and similarity(texts[2], TRUTH) > 0.95
    assert rep.details["pages_ocr"] == 2


@needs_tesseract
def test_scan_with_a_text_stamp_is_skipped_with_a_warning(tmp_path: Path) -> None:
    src = scan_pdf(tmp_path / "s.pdf", [text_image(), text_image()])
    with pymupdf.open(src) as doc:
        doc[0].insert_text((10, 10), "Signed digitally")
        doc.save(tmp_path / "stamped.pdf")
    (out,), report = run("ocr.pdf", [tmp_path / "stamped.pdf"], {}, tmp_path)
    assert report.details["pages_skipped"] == 1 and not report.ok
    assert any(w.startswith("Page 1: not recognised") for w in report.warnings), report


@needs_tesseract
@pytest.mark.parametrize(("tilt", "warns"), [(0, False), (2, False), (6, True)])
def test_tilted_scan_is_reported(tmp_path: Path, tilt: int, warns: bool) -> None:
    tilted = text_image().rotate(tilt, expand=True, fillcolor=255, resample=Image.BICUBIC)
    (_out,), report = run("ocr.pdf", [scan_pdf(tmp_path / "t.pdf", [tilted])], {}, tmp_path)
    assert any("tilted" in w for w in report.warnings) is warns, report
    if not warns:
        assert report.ok, report


@needs_tesseract
def test_images_to_searchable_pdf(tmp_path: Path) -> None:
    a, b = tmp_path / "a.jpg", tmp_path / "b.png"
    text_image().convert("RGB").save(a, quality=90)  # no dpi: laid out as 300 dpi
    text_image(LINES[:2], rotate=90).save(b)
    (out,), report = run("ocr.images_to_pdf", [a, b], {}, tmp_path)
    texts = pdf_text(out)
    assert len(texts) == 2 and similarity(texts[0], TRUTH) > 0.95
    assert similarity(texts[1], " ".join(LINES[:2])) > 0.9
    with pymupdf.open(out) as doc:
        assert abs(doc[0].rect.width - 1750 * 72 / 300) < 2  # 300 dpi page, not a 72 dpi poster
    assert report.ok, report


@needs_tesseract
def test_to_text_from_image_and_pdf(tmp_path: Path) -> None:
    img = tmp_path / "photo.png"
    text_image().save(img, dpi=(300, 300))
    (txt,), report = run("ocr.to_text", [img], {}, tmp_path / "img")
    body = txt.read_text(encoding="utf-8")
    assert txt.name == "photo.txt" and similarity(body, TRUTH) > 0.95
    assert unicodedata.is_normalized("NFC", body)
    assert report.ok, report

    pdf = scan_pdf(tmp_path / "s.pdf", [text_image(), text_image(LINES[:1])])
    (txt,), _ = run("ocr.to_text", [pdf], {}, tmp_path / "pdf")
    pages = txt.read_text(encoding="utf-8").split("\f")
    assert len(pages) == 2 and similarity(pages[1], LINES[0]) > 0.9


@needs_tesseract
def test_blank_page_warns(tmp_path: Path) -> None:
    src = scan_pdf(tmp_path / "blank.pdf", [Image.new("L", (1240, 1754), 255)])
    (out,), report = run("ocr.pdf", [src], {}, tmp_path)
    assert out.is_file() and not report.ok
    assert any("no text was recognised" in w for w in report.warnings)


@pytest.mark.parametrize(
    ("pixels", "points", "coarse"),
    [
        ((600, 823), (432, 592), True),  # a 100 dpi scan
        ((2480, 3508), (595, 842), False),  # 300 dpi A4
        ((3000, 4000), (3000, 4000), False),  # a photo tagged 72 dpi still has enough pixels
    ],
)
def test_low_resolution_scan(
    tmp_path: Path, pixels: tuple[int, int], points: tuple[int, int], coarse: bool
) -> None:
    img = tmp_path / "scan.png"
    Image.new("L", pixels, 255).save(img)
    doc = pymupdf.open()
    page = doc.new_page(width=points[0], height=points[1])
    page.insert_image(page.rect, filename=str(img))
    assert (mupdf.low_resolution_scan(page) is not None) is coarse
