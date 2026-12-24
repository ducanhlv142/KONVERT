from __future__ import annotations

from pathlib import Path

import pikepdf
import pymupdf
import pytest
from PIL import Image

from core.detect import detect
from core.errors import OperationFailed, ValidationFailed
from core.pagespec import parse_groups, parse_pages
from core.pipeline import run_operation
from core.registry import JobContext, accepts, get_registry, load_plugins
from plugins.pdf.common import page_count
from tests.pdfkit import VI_LINES, make_image, make_pdf, make_scan_pdf, nfc, page_texts


def run(op: str, inputs: list[Path], params: dict, tmp: Path):  # type: ignore[no-untyped-def]
    load_plugins()
    ctx = JobContext("j" * 22, tmp / "work", tmp / "out")
    result = run_operation(get_registry(), op, inputs, params, ctx)
    operation = get_registry().get(op)
    assert operation
    for path in inputs:  # what works here must also be offered on the web page
        found = detect(path, path.name)
        assert accepts(operation, found.mime, found.extension), (op, found)
    return result


# --- page specs -----------------------------------------------------------------------------------
def test_pagespec() -> None:
    assert parse_pages("1-3,5,8-", 9) == [0, 1, 2, 4, 7, 8]
    assert parse_pages("", 3) == [0, 1, 2] and parse_pages("all", 2) == [0, 1]
    assert parse_pages("-2", 5) == [0, 1]
    assert parse_pages("3-1", 5) == [2, 1, 0]
    assert parse_groups("1-2, 3", 4) == [[0, 1], [2]]
    for bad in ("0", "7", "a", "1-9", "--", ","):
        with pytest.raises(ValidationFailed):
            parse_pages(bad, 5)


# --- merge / split / rotate / organize / extract ----------------------------------------------
def test_merge_keeps_order_and_vietnamese(tmp_path: Path) -> None:
    a = make_pdf(tmp_path / "a.pdf", 2, fonts=True)
    b = make_pdf(tmp_path / "b.pdf", ["Đà Nẵng – Hà Nội", "Phở bò Nguyễn Văn Ấn"], fonts=True)
    (out,), report = run("pdf.merge", [a, b], {}, tmp_path)
    texts = page_texts(out)
    assert len(texts) == 4 and report.ok, report
    assert texts[2] == nfc("Đà Nẵng – Hà Nội") and texts[3] == nfc("Phở bò Nguyễn Văn Ấn")
    assert texts[0] == nfc(f"Trang 1: {VI_LINES[0]}")


def test_merge_rejects_encrypted_input(tmp_path: Path) -> None:
    a = make_pdf(tmp_path / "a.pdf", 1)
    locked = tmp_path / "locked.pdf"
    with pikepdf.open(a) as pdf:
        pdf.save(locked, encryption=pikepdf.Encryption(user="x", owner="y"))
    with pytest.raises(OperationFailed, match="password-protected"):
        run("pdf.merge", [a, locked], {}, tmp_path)


def test_split_modes(tmp_path: Path) -> None:
    src = make_pdf(
        tmp_path / "doc.pdf",
        7,
        toc=[[1, "Chương 1", 1], [2, "Mục 1.1", 2], [1, "Chương 2", 4], [1, "Chương 3", 6]],
    )
    outs, report = run("pdf.split", [src], {"mode": "ranges", "ranges": "1-3,4,5-"}, tmp_path / "r")
    assert [len(page_texts(o)) for o in outs] == [3, 1, 3] and report.ok
    assert [o.name for o in outs] == ["doc_part001.pdf", "doc_part002.pdf", "doc_part003.pdf"]
    outs, report = run("pdf.split", [src], {"mode": "every_n", "every_n": 3}, tmp_path / "n")
    assert [len(page_texts(o)) for o in outs] == [3, 3, 1] and report.ok
    outs, _ = run("pdf.split", [src], {"mode": "each_page"}, tmp_path / "e")
    assert len(outs) == 7
    outs, report = run("pdf.split", [src], {"mode": "bookmarks"}, tmp_path / "b")
    assert [len(page_texts(o)) for o in outs] == [3, 2, 2] and report.ok
    assert page_texts(outs[1])[0].startswith("Trang 4")
    outs, report = run("pdf.split", [src], {"mode": "size", "max_mb": 0.0001}, tmp_path / "s")
    assert len(outs) == 7 and report.ok  # one page per file at a tiny limit


@pytest.mark.parametrize("pages", [1, 3, 9])
def test_split_works_with_the_options_the_page_starts_with(tmp_path: Path, pages: int) -> None:
    outs, report = run("pdf.split", [make_pdf(tmp_path / "x.pdf", pages)], {}, tmp_path)
    assert report.ok and [page_count(o) for o in outs] == [1] * pages


def test_split_bookmarks_without_toc(tmp_path: Path) -> None:
    with pytest.raises(OperationFailed, match="bookmarks"):
        run("pdf.split", [make_pdf(tmp_path / "x.pdf", 3)], {"mode": "bookmarks"}, tmp_path)


def test_rotate(tmp_path: Path) -> None:
    src = make_pdf(tmp_path / "x.pdf", 3)
    (out,), report = run("pdf.rotate", [src], {"angle": 90, "pages": "2-3"}, tmp_path)
    with pikepdf.open(out) as pdf:
        assert [int(p.get("/Rotate", 0)) for p in pdf.pages] == [0, 90, 90]
    assert report.ok and page_texts(out) == page_texts(src)
    (again,), _ = run("pdf.rotate", [out], {"angle": 270, "pages": "all"}, tmp_path / "2")
    with pikepdf.open(again) as pdf:
        assert [int(p.get("/Rotate", 0)) % 360 for p in pdf.pages] == [270, 0, 0]


def test_organize_reorder_delete_duplicate_rotate(tmp_path: Path) -> None:
    src = make_pdf(tmp_path / "x.pdf", 5)
    refs = [{"page": 4}, {"page": 1, "rotate": 180}, {"page": 1}, {"page": 5, "rotate": 90}]
    (out,), report = run("pdf.organize", [src], {"pages": refs}, tmp_path)
    texts = page_texts(out)
    assert [t.split(":")[0] for t in texts] == ["Trang 4", "Trang 1", "Trang 1", "Trang 5"]
    with pikepdf.open(out) as pdf:
        assert [int(p.get("/Rotate", 0)) for p in pdf.pages] == [0, 180, 0, 90]
    assert report.ok
    with pytest.raises(ValidationFailed, match="out of range"):
        run("pdf.organize", [src], {"pages": [{"page": 6}]}, tmp_path / "bad")


def test_extract(tmp_path: Path) -> None:
    src = make_pdf(tmp_path / "x.pdf", 6)
    (out,), report = run("pdf.extract", [src], {"pages": "5,2-3"}, tmp_path)
    assert [t.split(":")[0] for t in page_texts(out)] == [
        "Trang 5",
        "Trang 2",
        "Trang 3",
    ] and report.ok


# --- compress -------------------------------------------------------------------------------------
def test_compress_lossless_preserves_text_and_shrinks(tmp_path: Path) -> None:
    src = make_pdf(tmp_path / "x.pdf", 30, fonts=True)
    doc = pymupdf.open(src)
    doc.save(tmp_path / "bloated.pdf", deflate=False, garbage=0)  # uncompressed streams
    (out,), report = run(
        "pdf.compress", [tmp_path / "bloated.pdf"], {"level": "lossless"}, tmp_path
    )
    assert out.stat().st_size < (tmp_path / "bloated.pdf").stat().st_size
    assert page_texts(out) == page_texts(src) and report.ok
    assert report.details["size_after"] == out.stat().st_size


def test_compress_never_grows(tmp_path: Path) -> None:
    src = make_pdf(tmp_path / "x.pdf", 1)
    (out,), report = run("pdf.compress", [src], {"level": "lossless"}, tmp_path)
    assert out.stat().st_size <= src.stat().st_size and report.ok


def test_compress_lossy_scan(tmp_path: Path) -> None:
    src = make_scan_pdf(tmp_path / "scan.pdf")
    (out,), report = run("pdf.compress", [src], {"level": "high"}, tmp_path)
    assert out.stat().st_size < src.stat().st_size * 0.7
    assert len(page_texts(out)) == 2 and report.ok


def test_compress_lossy_keeps_vietnamese_text(tmp_path: Path) -> None:
    src = make_pdf(tmp_path / "x.pdf", 4, fonts=True)
    (out,), report = run("pdf.compress", [src], {"level": "medium"}, tmp_path)
    assert page_texts(out) == page_texts(src) and report.ok


# --- passwords ------------------------------------------------------------------------------------
def test_protect_unlock_roundtrip(tmp_path: Path) -> None:
    src = make_pdf(tmp_path / "x.pdf", 2, fonts=True)
    params = {"user_password": "mật-khẩu-123", "allow_copy": False}
    (locked,), report = run("pdf.protect", [src], params, tmp_path / "p")
    assert report.ok
    with pytest.raises(pikepdf.PasswordError):
        pikepdf.open(locked)
    with pikepdf.open(locked, password="mật-khẩu-123") as pdf:
        assert pdf.is_encrypted and not pdf.allow.extract
    with pytest.raises(OperationFailed, match="Wrong password"):
        run("pdf.unlock", [locked], {"password": "sai"}, tmp_path / "u1")
    (open_pdf,), report = run("pdf.unlock", [locked], {"password": "mật-khẩu-123"}, tmp_path / "u2")
    assert report.ok and page_texts(open_pdf) == page_texts(src)
    with pytest.raises(ValidationFailed, match="not password-protected"):
        run("pdf.unlock", [src], {"password": "x"}, tmp_path / "u3")


# --- stamping ---------------------------------------------------------------------------------------
def _pixels_differ_near_centre(path: Path, page_index: int = 0) -> bool:
    with pymupdf.open(path) as doc:
        page = doc[page_index]
        pix = page.get_pixmap(
            dpi=72,
            clip=pymupdf.Rect(
                page.rect.width / 2 - 150,
                page.rect.height / 2 - 60,
                page.rect.width / 2 + 150,
                page.rect.height / 2 + 60,
            )
            if page.rotation == 0
            else None,
        )
        return any(b < 250 for b in pix.samples[:: pix.n])


def test_watermark_vietnamese_text(tmp_path: Path) -> None:
    src = make_pdf(tmp_path / "x.pdf", 3)
    (out,), report = run(
        "pdf.watermark", [src], {"text": "BẢN QUYỀN – Nguyễn", "pages": "1,3"}, tmp_path
    )
    texts = page_texts(out)
    assert (
        "BẢN QUYỀN – Nguyễn" in texts[0] and "BẢN QUYỀN" not in texts[1] and "BẢN QUYỀN" in texts[2]
    )
    assert report.ok and _pixels_differ_near_centre(out)
    assert out.stat().st_size < 200_000  # font is subset, not embedded whole per page


def test_watermark_tile_and_rotated_page(tmp_path: Path) -> None:
    src = make_pdf(tmp_path / "x.pdf", 1)
    (rot,), _ = run("pdf.rotate", [src], {"angle": 90}, tmp_path / "r")
    (out,), report = run(
        "pdf.watermark", [rot], {"text": "MẬT", "tile": True, "angle": 0}, tmp_path / "w"
    )
    with pymupdf.open(out) as doc:
        n = doc[0].get_text().count("MẬT")
        words = doc[0].get_text("words")
    assert n >= 4 and report.ok
    assert all(w[4] for w in words)


def test_watermark_rejects_bad_input(tmp_path: Path) -> None:
    src = make_pdf(tmp_path / "x.pdf", 1)
    with pytest.raises(ValidationFailed):
        run("pdf.watermark", [src], {"text": "x", "color": "red"}, tmp_path)
    with pytest.raises(ValidationFailed):
        run("pdf.watermark", [src], {"text": "x", "pages": "9"}, tmp_path / "2")


def test_page_numbers(tmp_path: Path) -> None:
    src = make_pdf(tmp_path / "x.pdf", ["Một", "Hai", "Ba", "Bốn"])
    (out,), report = run(
        "pdf.page_numbers",
        [src],
        {"template": "Trang {n}/{total}", "start": 5, "pages": "2-4", "position": "bottom-right"},
        tmp_path,
    )
    texts = page_texts(out)
    assert (
        texts[0] == "Một"
        and texts[1] == "Hai Trang 5/4"
        and texts[3] == "Bốn Trang 7/4"
        and report.ok
    )
    with pymupdf.open(out) as doc:  # bottom-right: the number sits in the lower right corner
        words = [w for w in doc[1].get_text("words") if w[4] == "5/4"]
        rect = doc[1].rect
        assert words and words[0][0] > rect.width / 2 and words[0][1] > rect.height * 0.8
    with pytest.raises(ValidationFailed, match=r"\{n\}"):
        run("pdf.page_numbers", [src], {"template": "Trang"}, tmp_path / "bad")


def test_page_numbers_on_rotated_page_stay_inside(tmp_path: Path) -> None:
    src = make_pdf(tmp_path / "x.pdf", 1)
    (rot,), _ = run("pdf.rotate", [src], {"angle": 90}, tmp_path / "r")
    (out,), _ = run("pdf.page_numbers", [rot], {"position": "bottom-center"}, tmp_path / "n")
    with pymupdf.open(out) as doc:
        page = doc[0]
        # What the viewer sees (landscape after rotation). 144 dpi so that a thin "1" in any font
        # covers clearly more pixels than the threshold.
        pix = page.get_pixmap(dpi=144)
        rows = range(pix.height - 120, pix.height - 20)
        cols = range(pix.width // 2 - 80, pix.width // 2 + 80)
        dark = sum(1 for y in rows for x in cols if pix.pixel(x, y)[0] < 128)
        assert dark > 10  # a digit is drawn near the bottom centre, upright or not


def test_stamp_image_keeps_original_pixels(tmp_path: Path) -> None:
    src = make_pdf(tmp_path / "x.pdf", 2)
    sig = make_image(tmp_path / "sig.png", "PNG", (640, 240))
    (out,), report = run("pdf.stamp_image", [src, sig], {"pages": "2", "width_pct": 30}, tmp_path)
    with pymupdf.open(out) as doc:
        assert doc[0].get_images() == []
        info = doc[1].get_image_info(xrefs=True)[0]
        assert (info["width"], info["height"]) == (640, 240)  # not resampled
    assert report.ok
    jpg = make_image(tmp_path / "seal.jpg", "JPEG", (500, 500))
    (out2,), _ = run("pdf.stamp_image", [src, jpg], {}, tmp_path / "j")
    with pymupdf.open(out2) as doc:
        assert doc[0].get_image_info()[0]["width"] == 500
    (swapped,), report = run("pdf.stamp_image", [sig, src], {}, tmp_path / "swap")  # any order
    with pymupdf.open(swapped) as doc:
        assert report.ok and doc.page_count == 2 and doc[0].get_image_info()[0]["width"] == 640
    with pytest.raises(ValidationFailed, match="one PDF and one PNG"):
        run("pdf.stamp_image", [src, src], {}, tmp_path / "two")


# --- images ---------------------------------------------------------------------------------------
def test_images_to_pdf_embeds_jpeg_unchanged(tmp_path: Path) -> None:
    jpg = make_image(tmp_path / "a.jpg", "JPEG", (400, 300))
    png = make_image(tmp_path / "b.png", "PNG", (200, 400))
    (out,), report = run("image.to_pdf", [jpg, png], {"page_size": "fit"}, tmp_path)
    assert report.ok
    with pymupdf.open(out) as doc:
        assert doc.page_count == 2
        first = doc[0].get_image_info()[0]
        assert (first["width"], first["height"]) == (400, 300)
        assert abs(doc[0].rect.width - 400) < 1  # 72 dpi default → 1 px = 1 pt
        assert (
            doc.extract_image(doc[0].get_images()[0][0])["ext"] == "jpeg"
        )  # not re-encoded to PNG
    (a4,), _ = run(
        "image.to_pdf", [jpg, png], {"page_size": "a4", "margin_mm": 10}, tmp_path / "a4"
    )
    with pymupdf.open(a4) as doc:
        assert doc[0].rect.width > doc[0].rect.height  # landscape image → landscape page
        assert doc[1].rect.width < doc[1].rect.height


def test_images_to_pdf_applies_exif_orientation_and_webp(tmp_path: Path) -> None:
    rotated = make_image(tmp_path / "r.jpg", "JPEG", (300, 100), exif_orientation=6)
    webp = make_image(tmp_path / "w.webp", "WEBP", (80, 60))
    (out,), report = run("image.to_pdf", [rotated, webp], {}, tmp_path)
    with pymupdf.open(out) as doc:
        assert (doc[0].rect.width, doc[0].rect.height) == (100, 300)  # upright, not sideways
        assert doc.page_count == 2 and report.ok


def test_images_to_pdf_rejects_non_image(tmp_path: Path) -> None:
    bad = tmp_path / "x.png"
    bad.write_bytes(b"not an image")
    with pytest.raises(OperationFailed, match="readable image"):
        run("image.to_pdf", [bad], {}, tmp_path)


def test_pdf_to_images(tmp_path: Path) -> None:
    src = make_pdf(tmp_path / "doc.pdf", 4)
    outs, report = run(
        "pdf.to_images", [src], {"format": "png", "dpi": 72, "pages": "2-3"}, tmp_path
    )
    assert [o.name for o in outs] == ["doc_p002.png", "doc_p003.png"] and report.ok
    from PIL import Image

    with Image.open(outs[0]) as im:
        assert im.size == (595, 842)
    jpgs, _ = run(
        "pdf.to_images", [src], {"format": "jpg", "dpi": 100, "pages": "1"}, tmp_path / "j"
    )
    assert jpgs[0].suffix == ".jpg"


def test_damaged_pdf_gives_friendly_error(tmp_path: Path) -> None:
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.4\ngarbage")
    for op, params in (("pdf.rotate", {}), ("pdf.compress", {}), ("pdf.watermark", {"text": "x"})):
        with pytest.raises(OperationFailed, match="not a valid PDF"):
            run(op, [bad], params, tmp_path / op)


def test_watermark_after_page_numbers_uses_separate_fonts(tmp_path: Path) -> None:
    """Regression: a reused font name made the watermark pick up the digits-only subset (tofu)."""
    src = make_pdf(tmp_path / "x.pdf", 1)
    (numbered,), _ = run("pdf.page_numbers", [src], {"template": "Trang {n}"}, tmp_path / "n")
    (out,), _ = run("pdf.watermark", [numbered], {"text": "BẢN QUYỀN", "angle": 0}, tmp_path / "w")
    with pymupdf.open(out) as doc:
        page = doc[0]
        names = {f[4] for f in page.get_fonts() if f[4].startswith("kv")}
        assert len(names) == 2
        chars = {
            c["c"]
            for b in page.get_text("rawdict")["blocks"]
            for ln in b["lines"]
            for sp in ln["spans"]
            for c in sp["chars"]
        }
        assert {"Ả", "Ề"} <= chars


@pytest.mark.parametrize("angle", [0, 90, 180, 270])
def test_stamp_image_is_upright_on_rotated_pages(tmp_path: Path, angle: int) -> None:
    from PIL import Image

    img = Image.new("RGB", (120, 120), (255, 0, 0))
    img.paste((0, 0, 255), (0, 60, 120, 120))  # top red, bottom blue
    png = tmp_path / "ab.png"
    img.save(png)
    src = make_pdf(tmp_path / "x.pdf", 1)
    if angle:
        (src,), _ = run("pdf.rotate", [src], {"angle": angle}, tmp_path / "r")
    (out,), _ = run(
        "pdf.stamp_image", [src, png], {"x_pct": 50, "y_pct": 50, "width_pct": 30}, tmp_path / "s"
    )
    with pymupdf.open(out) as doc:
        pix = doc[0].get_pixmap(dpi=72)
        red_y, blue_y = [], []
        for y in range(pix.height):
            for x in range(0, pix.width, 4):
                r, g, b = pix.pixel(x, y)[:3]
                if r > 200 and g < 60 and b < 60:
                    red_y.append(y)
                elif b > 200 and r < 60 and g < 60:
                    blue_y.append(y)
    assert red_y and blue_y
    assert sum(red_y) / len(red_y) < sum(blue_y) / len(blue_y)  # red stays above blue visually


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_stamp_on_cropped_rotated_page(tmp_path: Path, rotation: int) -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=700, height=900)
    page.set_cropbox(pymupdf.Rect(70, 40, 470, 640))
    page.set_rotation(rotation)
    doc.save(tmp_path / "crop.pdf")
    stamp = tmp_path / "stamp.png"
    Image.new("RGB", (60, 30), (0, 0, 0)).save(stamp)
    params = {"x_pct": 80, "y_pct": 85, "width_pct": 20}
    (out,), _ = run("pdf.stamp_image", [tmp_path / "crop.pdf", stamp], params, tmp_path)
    with pymupdf.open(out) as result:
        pix = result[0].get_pixmap(dpi=72, colorspace=pymupdf.csGRAY)  # as the reader sees it
    dark = [(x, y) for y in range(pix.height) for x in range(pix.width) if pix.pixel(x, y)[0] < 128]
    assert dark, "the stamp is not on the page"
    width, height = pix.width * 0.2, pix.width * 0.1
    expected = (
        pix.width * 0.8 - width / 2,
        pix.height * 0.85 - height / 2,
        pix.width * 0.8 + width / 2,
        pix.height * 0.85 + height / 2,
    )
    got = (
        min(x for x, _ in dark),
        min(y for _, y in dark),
        max(x for x, _ in dark) + 1,
        max(y for _, y in dark) + 1,
    )
    assert max(abs(a - b) for a, b in zip(got, expected, strict=True)) <= 2, (got, expected)
