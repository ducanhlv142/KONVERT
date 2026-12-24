"""Drawings: CorelDRAW, Visio, Publisher, PageMaker, Windows pictures, XPS and SVG."""

from __future__ import annotations

import gzip
import shutil
import struct
import zipfile
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

from core import ole
from core.detect import detect
from core.errors import OperationFailed, ValidationFailed
from plugins.drawing import pictures
from tests.pdfkit import nfc
from tests.samplekit import sample
from tests.test_pdf_ops import run

needs_libreoffice = pytest.mark.skipif(
    shutil.which("soffice") is None, reason="LibreOffice is not installed"
)
VI = "Sơ đồ quy trình: Tiếp nhận hồ sơ, Phê duyệt, Đóng gói"


def _mm(page: pymupdf.Page) -> tuple[float, float]:
    return round(page.rect.width / 72 * 25.4, 1), round(page.rect.height / 72 * 25.4, 1)


def _svg(path: Path, attributes: str, body: str = "") -> Path:
    body = body or '<rect x="10" y="10" width="30" height="20" fill="#ff0000"/>'
    path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" {attributes}>{body}</svg>', "utf-8")
    return path


@pytest.mark.parametrize(
    ("name", "extension"),
    [
        ("corel.cdr", "cdr"), ("corel.cmx", "cmx"), ("visio.vsd", "vsd"), ("visio.vsdx", "vsdx"),
        ("publisher.pub", "pub"), ("pagemaker.pmd", "pmd"), ("wordperfect.wpg", "wpg"),
        ("picture.emf", "emf"), ("picture.wmf", "wmf"), ("formula.wmf", "wmf"),
        ("text.xps", "xps"), ("letter.wpd", "wpd"), ("apple 2009.pages", "pages"),
        ("apple 2013.pages", "pages"), ("apple 2013.numbers", "numbers"), ("apple 2018.key", "key"),
    ],
)  # fmt: skip
def test_the_content_tells_the_format(tmp_path: Path, name: str, extension: str) -> None:
    path = sample(name, tmp_path)
    found = detect(path, name)
    assert (found.extension, found.confidence, found.extension_mismatch) == (
        extension, "high", False,
    )  # fmt: skip
    if extension != "numbers":  # only its name tells it from Pages
        wrong = detect(path, "a.docx")
        assert wrong.extension == extension and wrong.extension_mismatch


def test_a_zip_with_such_names_stays_a_zip(tmp_path: Path) -> None:
    path = tmp_path / "site.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("index.xml", "<a/>")
        archive.writestr("visio/x.txt", "x")
    assert detect(path, "site.zip").extension == "zip"


def test_damaged_containers_are_refused(tmp_path: Path) -> None:
    data = sample("visio.vsd", tmp_path).read_bytes()
    path = tmp_path / "a.vsd"
    path.write_bytes(data)
    with ole.CompoundFile(path) as good:
        assert good.read("VisioDocument").startswith(b"Visio (TM) Drawing")
        assert good.entries["VisioDocument"].size == len(good.read("VisioDocument"))
    for cut in (8, 100, 600, 3000):
        path.write_bytes(data[:cut])
        ole.names(path)  # must not fail or hang, whatever it finds
    path.write_bytes(data[:512] + b"\xff" * 5000)
    assert ole.names(path) == set()


@needs_libreoffice
def test_corel_drawing_keeps_its_colours_and_page(tmp_path: Path) -> None:
    src = sample("corel.cdr", tmp_path)
    (pdf,), report = run("drawing.convert", [src], {}, tmp_path / "pdf")
    assert report.ok and pdf.name == "corel.pdf"
    with pymupdf.open(pdf) as doc:
        assert doc.page_count == 1 and _mm(doc[0]) == (210.0, 297.0)
        assert len(doc[0].get_drawings()) > 4  # shapes, not one picture
    (png,), _ = run("drawing.convert", [src], {"target": "png", "dpi": 72}, tmp_path / "png")
    with Image.open(png) as im:
        assert im.size == pytest.approx((595, 842), abs=1)
        colours = {c for _, c in im.convert("RGB").getcolors(1_000_000)}
    assert {(0, 0, 255), (255, 0, 0), (102, 153, 255), (0, 102, 51)} <= colours


@needs_libreoffice
@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("visio.vsd", "test"), ("visio.vsdx", "everywhere!"), ("publisher.pub", "0123456789abcdef"),
        ("pagemaker.pmd", "Hello"),
    ],
)  # fmt: skip
def test_text_of_drawings_stays_text(tmp_path: Path, name: str, text: str) -> None:
    (pdf,), report = run("drawing.convert", [sample(name, tmp_path)], {}, tmp_path / "x")
    assert report.ok
    with pymupdf.open(pdf) as doc:
        assert text in " ".join(p.get_text() for p in doc)


@needs_libreoffice
@pytest.mark.parametrize("name", ["corel.cmx", "wordperfect.wpg"])
def test_other_vector_pictures(tmp_path: Path, name: str) -> None:
    (svg,), report = run(
        "drawing.convert", [sample(name, tmp_path)], {"target": "svg"}, tmp_path / "x"
    )
    assert report.ok and "<path" in svg.read_text("utf-8")


@needs_libreoffice
@pytest.mark.parametrize(
    ("name", "size"),
    [("picture.emf", (80.0, 20.0)), ("picture.wmf", (49.4, 14.8)), ("picture.emz", (3.0, 3.0))],
)
def test_windows_pictures_keep_their_exact_size(
    tmp_path: Path, name: str, size: tuple[float, float]
) -> None:
    (pdf,), report = run("drawing.convert", [sample(name, tmp_path)], {}, tmp_path / "x")
    assert report.ok
    with pymupdf.open(pdf) as doc:
        assert _mm(doc[0]) == pytest.approx(size, abs=0.2)


@needs_libreoffice
def test_a_picture_without_a_size_is_cut_out(tmp_path: Path) -> None:
    src = sample("formula.wmf", tmp_path)
    assert pictures.size_mm(src.read_bytes()) is None
    (pdf,), report = run("drawing.convert", [src], {}, tmp_path / "x")
    with pymupdf.open(pdf) as doc:
        width, height = _mm(doc[0])
    assert report.ok and 150 < width < 210 and 60 < height < 110


def test_sizes_of_windows_pictures() -> None:
    def wmf(left: int, top: int, right: int, bottom: int, inch: int) -> bytes:
        return b"\xd7\xcd\xc6\x9a\0\0" + struct.pack("<4hH", left, top, right, bottom, inch)

    assert pictures.size_mm(wmf(0, 0, 1440, 720, 1440)) == (25.4, 12.7)
    assert pictures.size_mm(wmf(720, 720, -720, 0, 1440)) == (25.4, 12.7)  # mirrored
    assert pictures.size_mm(wmf(0, 0, 1440, 720, 0)) is None
    assert pictures.size_mm(wmf(0, 0, 0, 0, 1440)) is None
    assert pictures.size_mm(b"\xd7\xcd\xc6\x9a") is None


@needs_libreoffice
def test_a_drawing_of_our_own_keeps_vietnamese_words(tmp_path: Path) -> None:
    ns = "urn:oasis:names:tc:opendocument:xmlns:"
    src = tmp_path / "sơ đồ.fodg"
    src.write_text(
        f'<?xml version="1.0" encoding="UTF-8"?><office:document xmlns:office="{ns}office:1.0" '
        f'xmlns:draw="{ns}drawing:1.0" xmlns:text="{ns}text:1.0" '
        f'xmlns:svg="{ns}svg-compatible:1.0" office:version="1.3" '
        'office:mimetype="application/vnd.oasis.opendocument.graphics"><office:body>'
        "<office:drawing><draw:page>"
        '<draw:frame svg:x="1cm" svg:y="1cm" svg:width="15cm" svg:height="2cm"><draw:text-box>'
        f"<text:p>{VI}</text:p></draw:text-box></draw:frame></draw:page>"
        "<draw:page/></office:drawing></office:body></office:document>",
        encoding="utf-8",
    )
    outs, report = run("drawing.convert", [src], {"target": "png"}, tmp_path / "png")
    assert [o.name for o in outs] == ["sơ đồ_p001.png", "sơ đồ_p002.png"]
    assert report.ok and report.details["missing_words_ratio"] == 0
    (pdf,), _ = run("drawing.convert", [src], {}, tmp_path / "pdf")
    with pymupdf.open(pdf) as doc:
        assert VI in nfc(" ".join(doc[0].get_text().split()))


@needs_libreoffice
def test_an_empty_drawing_says_so(tmp_path: Path) -> None:
    ns = "urn:oasis:names:tc:opendocument:xmlns:"
    src = tmp_path / "a.fodg"
    src.write_text(
        f'<office:document xmlns:office="{ns}office:1.0" xmlns:draw="{ns}drawing:1.0" '
        'office:version="1.3" office:mimetype="application/vnd.oasis.opendocument.graphics">'
        "<office:body><office:drawing><draw:page/></office:drawing></office:body></office:document>",
        encoding="utf-8",
    )
    _, report = run("drawing.convert", [src], {}, tmp_path / "x")
    assert report.warnings == ["The result is empty. Nothing in this drawing could be read."]


@needs_libreoffice
def test_what_libreoffice_cannot_read_is_not_printed_as_text(tmp_path: Path) -> None:
    src = tmp_path / "a.vsd"  # the right container around nonsense
    data = bytearray(sample("visio.vsd", tmp_path).read_bytes())
    with ole.CompoundFile(src.with_name("visio.vsd")) as good:
        start = 512 * (good.entries["VisioDocument"].start + 1)
    data[start : start + 400] = b"nothing of use here " * 20
    src.write_bytes(data)
    with pytest.raises(OperationFailed, match="could not be converted"):
        run("drawing.convert", [src], {}, tmp_path / "x")


def test_xps_to_pdf_keeps_text(tmp_path: Path) -> None:
    (pdf,), report = run("drawing.convert", [sample("text.xps", tmp_path)], {}, tmp_path / "x")
    assert report.ok
    with pymupdf.open(pdf) as doc:
        assert "Large font size" in doc[0].get_text() and _mm(doc[0]) == (210.1, 297.1)
        assert doc[0].get_images() == []


@pytest.mark.parametrize(
    ("attributes", "size"),
    [
        ('width="100" height="50"', (26.5, 13.2)),
        ('width="100px" height="50px" viewBox="0 0 200 100"', (26.5, 13.2)),
        ('width="100mm" height="50mm"', (100.0, 50.0)),
        ('width="1in" height="2.54cm"', (25.4, 25.4)),
        ('viewBox="0 0 200 100"', (52.9, 26.5)),
        ('width="100%" height="100%" viewBox="0 0 300 100"', (79.4, 26.5)),
        ('width="50mm" viewBox="0 0 200 100"', (50.0, 25.0)),
    ],
)
def test_svg_keeps_its_real_size(
    tmp_path: Path, attributes: str, size: tuple[float, float]
) -> None:
    (pdf,), report = run("drawing.convert", [_svg(tmp_path / "a.svg", attributes)], {}, tmp_path)
    assert report.ok
    with pymupdf.open(pdf) as doc:
        assert _mm(doc[0]) == pytest.approx(size, abs=0.11)
        assert len(doc[0].get_drawings()) == 1


def test_svg_content_grows_with_the_picture(tmp_path: Path) -> None:
    """10 to 40 of 100 units must stay 10 to 40 percent of the picture, in every unit."""
    for number, attributes in enumerate(
        ('width="100" height="100"', 'width="100mm" height="100mm" viewBox="0 0 100 100"')
    ):
        src = _svg(tmp_path / f"{number}.svg", attributes)
        params = {"target": "png", "svg_dpi": 96}
        (png,), _ = run("image.convert", [src], params, tmp_path / str(number))
        with Image.open(png) as im:
            assert im.size == ((100, 100) if number == 0 else (378, 378))
            box = im.getchannel("A").getbbox()
            share = [round(100 * v / im.width) for v in box or ()]
        assert share == pytest.approx([10, 10, 40, 30], abs=1)


def test_svgz_and_wrong_contents(tmp_path: Path) -> None:
    svg = _svg(tmp_path / "a.svg", 'width="100" height="50"')
    packed = tmp_path / "b.svgz"
    packed.write_bytes(gzip.compress(svg.read_bytes()))
    (pdf,), report = run("drawing.convert", [packed], {}, tmp_path / "x")
    assert report.ok and pdf.name == "b.pdf"
    packed.write_bytes(gzip.compress(b"plain text"))
    with pytest.raises(ValidationFailed, match="not a supported drawing"):
        run("drawing.convert", [packed], {}, tmp_path / "y")
    packed.write_bytes(gzip.compress(svg.read_bytes())[:40])
    with pytest.raises(OperationFailed, match="damaged"):
        run("drawing.convert", [packed], {}, tmp_path / "z")
