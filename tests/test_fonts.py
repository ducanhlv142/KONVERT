from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTCollection, TTFont
from PIL import Image, ImageDraw, ImageFont

from core.adapters import mupdf
from core.detect import detect
from core.errors import OperationFailed
from tests.test_pdf_ops import run

WEB = ["woff", "woff2"] if importlib.util.find_spec("brotli") else ["woff"]
LETTERS = "AếĐ中"


def _font(path: Path, *, cff: bool = False, name: str = "Thu", restricted: bool = False) -> Path:
    """A small real font: every letter is a box of its own size."""
    names = [".notdef", *(f"g{i}" for i in range(len(LETTERS)))]
    fb = FontBuilder(1000, isTTF=not cff)
    fb.setupGlyphOrder(names)
    fb.setupCharacterMap({ord(c): f"g{i}" for i, c in enumerate(LETTERS)})
    shapes = {}
    for i, glyph in enumerate(names):
        pen = T2CharStringPen(600, None) if cff else TTGlyphPen(None)
        pen.moveTo((50, 0))
        for x, y in ((50, 200 + 100 * i), (400 + 20 * i, 200 + 100 * i), (400 + 20 * i, 0)):
            pen.lineTo((x, y))
        pen.closePath()
        shapes[glyph] = pen.getCharString() if cff else pen.glyph()
    if cff:
        fb.setupCFF(name, {}, shapes, {})
    else:
        fb.setupGlyf(shapes)
    fb.setupHorizontalMetrics({n: (500 + 10 * i, 50) for i, n in enumerate(names)})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": name, "styleName": "Regular", "psName": name})
    fb.setupOS2(fsType=2 if restricted else 0)
    fb.setupPost()
    fb.save(str(path))
    return path


@pytest.mark.parametrize("cff", [False, True])
@pytest.mark.parametrize("web", WEB)
def test_desktop_to_web_and_back(tmp_path: Path, cff: bool, web: str) -> None:
    ext = "otf" if cff else "ttf"
    src = _font(tmp_path / f"chữ.{ext}", cff=cff)
    assert detect(src, src.name).extension == ext
    (out,), report = run("font.convert", [src], {"target": web}, tmp_path / "a")
    assert report.ok, report
    assert detect(out, out.name).extension == web and out.name == f"chữ.{web}"
    (back,), report = run("font.convert", [out], {"target": "desktop"}, tmp_path / "b")
    assert report.ok and back.suffix == f".{ext}", report
    a, b = TTFont(src), TTFont(back)
    assert a.getGlyphOrder() == b.getGlyphOrder() and a.getBestCmap() == b.getBestCmap()


def _drawn(font: Path, text: str) -> Image.Image:
    im = Image.new("L", (900, 120), 255)
    ImageDraw.Draw(im).text((10, 10), text, font=ImageFont.truetype(str(font), 60))
    return im


@pytest.mark.parametrize("web", WEB)
def test_real_font_draws_vietnamese_the_same(tmp_path: Path, web: str) -> None:
    real = mupdf.find_font()
    if real is None:
        pytest.skip("no system font")
    text = "Tiếng Việt: Đường về quê ữ ₫"
    (out,), report = run("font.convert", [real], {"target": web}, tmp_path / "a")
    assert not [w for w in report.warnings if "embedding" not in w], report
    (small,), report = run(
        "font.convert", [real], {"target": web, "letters": "latin + vietnamese"}, tmp_path / "s"
    )
    assert not [w for w in report.warnings if "embedding" not in w], report
    assert small.stat().st_size < out.stat().st_size
    for n, made in enumerate((out, small)):
        (back,), _ = run("font.convert", [made], {"target": "desktop"}, tmp_path / f"b{n}")
        assert _drawn(back, text).tobytes() == _drawn(real, text).tobytes()


def test_letters_outside_the_choice_are_dropped(tmp_path: Path) -> None:
    src = _font(tmp_path / "a.ttf")
    params = {"target": "desktop", "letters": "latin + vietnamese"}
    (out,), report = run("font.convert", [src], params, tmp_path)
    assert report.ok and set(TTFont(out).getBestCmap()) == {ord(c) for c in "AếĐ"}


def test_collection_gives_one_file_per_font(tmp_path: Path) -> None:
    pack = TTCollection()
    pack.fonts = [TTFont(_font(tmp_path / f"{n}.ttf", name=n)) for n in ("Một", "Hai")]
    pack.save(str(tmp_path / "bộ.ttc"))
    outs, report = run("font.convert", [tmp_path / "bộ.ttc"], {"target": "desktop"}, tmp_path)
    assert len(outs) == 2 and outs[1].name == "Hai.ttf" and report.ok, (outs, report)


def test_embedding_rights_and_damaged_files(tmp_path: Path) -> None:
    src = _font(tmp_path / "a.ttf", restricted=True)
    _, report = run("font.convert", [src], {"target": "woff"}, tmp_path)
    assert "does not allow embedding" in report.warnings[0]
    bad = tmp_path / "b.ttf"
    bad.write_bytes(src.read_bytes()[:200])
    with pytest.raises(OperationFailed):
        run("font.convert", [bad], {"target": "woff"}, tmp_path / "x")
