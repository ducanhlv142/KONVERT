"""CAD plugin: scale is measured on the output, not taken from the parameters."""

from __future__ import annotations

import re
from pathlib import Path

import ezdxf
import pymupdf
import pytest
from PIL import Image

from core.detect import detect
from core.errors import OperationFailed, ValidationFailed
from tests.conftest import upload
from tests.test_api import _wait
from tests.test_pdf_ops import run

PT_TO_MM = 25.4 / 72


def make_dxf(path: Path, *, width: float = 4000, height: float = 3000, units: int = 4) -> Path:
    """A rectangle of `width` x `height` drawing units with a Vietnamese label."""
    doc = ezdxf.new("R2018", setup=True)
    doc.header["$INSUNITS"] = units
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (width, 0), (width, height), (0, height)], close=True)
    msp.add_text(
        "Phòng ngủ - Đường ống nước", height=height / 15, dxfattribs={"style": "OpenSans"}
    ).set_placement((width * 0.05, height / 2))
    doc.saveas(path)
    return path


def frame_mm(pdf: Path) -> tuple[float, float, float, float]:
    """(width, height, left, top) in mm of the outline rectangle on the page."""
    page = pymupdf.open(pdf)[0]
    strokes = [d["rect"] for d in page.get_drawings() if "s" in d["type"]]
    box = max(strokes, key=lambda r: r.width * r.height)
    return tuple(v * PT_TO_MM for v in (box.width, box.height, box.x0, box.y0))  # type: ignore[return-value]


def test_dxf_is_detected(tmp_path: Path) -> None:
    assert detect(make_dxf(tmp_path / "a.dxf")).mime == "image/vnd.dxf"


@pytest.mark.parametrize(
    ("scale", "paper", "size"),
    [("1:50", "A3", (80.0, 60.0)), ("1:20", "A4", (200.0, 150.0)), ("1:5", "auto", (800.0, 600.0))],
)
def test_pdf_is_exactly_to_scale(
    tmp_path: Path, scale: str, paper: str, size: tuple[float, float]
) -> None:
    src = make_dxf(tmp_path / "mặt bằng.dxf")
    (out,), report = run("cad.dxf_convert", [src], {"scale": scale, "paper": paper}, tmp_path)
    width, height, left, top = frame_mm(out)
    assert width == pytest.approx(size[0], abs=0.02) and height == pytest.approx(size[1], abs=0.02)
    page = pymupdf.open(out)[0].rect
    assert left + width / 2 == pytest.approx(page.width * PT_TO_MM / 2, abs=0.05)
    assert top + height / 2 == pytest.approx(page.height * PT_TO_MM / 2, abs=0.05)
    expected = {"A3": (420, 297), "A4": (297, 210), "auto": (820, 620)}[paper]
    assert (page.width * PT_TO_MM, page.height * PT_TO_MM) == pytest.approx(expected, abs=0.01)
    assert report.ok, report
    assert out.name == "mặt bằng.pdf"


@pytest.mark.parametrize(("units", "name", "width"), [(6, "m", 4.0), (5, "cm", 400.0)])
def test_unit_of_the_file_is_used(tmp_path: Path, units: int, name: str, width: float) -> None:
    src = make_dxf(tmp_path / "a.dxf", width=width, height=width * 0.75, units=units)
    (out,), report = run("cad.dxf_convert", [src], {"scale": "1:50"}, tmp_path)
    assert frame_mm(out)[0] == pytest.approx(80.0, abs=0.02) and report.details["unit"] == name


def test_unknown_unit_must_be_chosen(tmp_path: Path) -> None:
    src = make_dxf(tmp_path / "a.dxf", units=0)
    with pytest.raises(ValidationFailed, match="unit"):
        run("cad.dxf_convert", [src], {"scale": "1:50"}, tmp_path / "a")
    (out,), _ = run("cad.dxf_convert", [src], {"scale": "1:50", "units": "mm"}, tmp_path / "b")
    assert frame_mm(out)[0] == pytest.approx(80.0, abs=0.02)


def test_drawing_is_never_silently_cropped(tmp_path: Path) -> None:
    with pytest.raises(ValidationFailed, match="does not fit"):
        run("cad.dxf_convert", [make_dxf(tmp_path / "a.dxf")], {"scale": "1:5"}, tmp_path)


def test_png_and_svg_keep_the_paper_size(tmp_path: Path) -> None:
    src = make_dxf(tmp_path / "a.dxf")
    params = {"scale": "1:50", "paper": "A4"}
    (png,), _ = run("cad.dxf_convert", [src], {**params, "target": "png"}, tmp_path / "p")
    with Image.open(png) as im:
        assert im.size == (pytest.approx(297 / 25.4 * 200, abs=1), pytest.approx(1654, abs=1))
        dark = [
            x for x in range(im.width) if im.convert("L").getpixel((x, im.height // 4 + 250)) < 128
        ]
        assert dark, "the outline should be visible"
    (svg,), _ = run("cad.dxf_convert", [src], {**params, "target": "svg"}, tmp_path / "s")
    head = re.search(r"<svg[^>]*>", svg.read_text(encoding="utf-8"))
    assert head and 'width="297.000mm"' in head[0] and 'height="210.000mm"' in head[0]


def test_legacy_vietnamese_fonts_are_reported(tmp_path: Path) -> None:
    doc = ezdxf.new("R2018")
    doc.styles.add("TCVN", font=".VnArial.ttf")
    doc.modelspace().add_line((0, 0), (100, 100))
    doc.saveas(tmp_path / "a.dxf")
    params = {"convert_vietnamese_fonts": False}
    _, report = run("cad.dxf_convert", [tmp_path / "a.dxf"], params, tmp_path)
    assert not report.ok and any("TCVN3" in w for w in report.warnings)


def test_referenced_image_is_not_read(tmp_path: Path) -> None:
    secret = tmp_path / "secret.png"
    Image.new("RGB", (40, 40), (255, 0, 0)).save(secret)
    doc = ezdxf.new("R2018")
    image_def = doc.add_image_def(filename=str(secret), size_in_pixel=(40, 40))
    doc.modelspace().add_image(image_def, insert=(0, 0), size_in_units=(100, 100))
    doc.saveas(tmp_path / "a.dxf")
    (out,), report = run("cad.dxf_convert", [tmp_path / "a.dxf"], {}, tmp_path)
    pix = pymupdf.open(out)[0].get_pixmap(dpi=50)
    assert not any(pix.pixel(x, pix.height // 2) == (255, 0, 0) for x in range(pix.width))
    assert any("Pictures" in w for w in report.warnings)


def test_empty_and_broken_files(tmp_path: Path) -> None:
    ezdxf.new("R2018").saveas(tmp_path / "empty.dxf")
    with pytest.raises(OperationFailed, match="nothing to draw"):
        run("cad.dxf_convert", [tmp_path / "empty.dxf"], {}, tmp_path / "e")
    (tmp_path / "bad.dxf").write_text("0\nSECTION\nthis is not a drawing", encoding="utf-8")
    with pytest.raises(OperationFailed):
        run("cad.dxf_convert", [tmp_path / "bad.dxf"], {}, tmp_path / "b")


@pytest.mark.parametrize("kind", ["TEXT", "MTEXT"])
def test_characters_without_a_glyph_are_reported(tmp_path: Path, kind: str) -> None:
    doc = ezdxf.new("R2018", setup=True)
    msp = doc.modelspace()
    attribs = {"style": "OpenSans"}
    if kind == "TEXT":
        msp.add_text("Bản vẽ 图层", height=10, dxfattribs=attribs)
    else:
        msp.add_mtext("Bản vẽ 图层", dxfattribs={**attribs, "char_height": 10})
    doc.saveas(tmp_path / "a.dxf")
    _, report = run("cad.dxf_convert", [tmp_path / "a.dxf"], {}, tmp_path)
    assert not report.ok and any("empty boxes" in w and "图" in w for w in report.warnings)


def test_monochrome_draws_black_only(tmp_path: Path) -> None:
    doc = ezdxf.new("R2018")
    doc.modelspace().add_line((0, 0), (100, 100), dxfattribs={"color": 1})
    doc.saveas(tmp_path / "a.dxf")
    (out,), _ = run("cad.dxf_convert", [tmp_path / "a.dxf"], {"monochrome": True}, tmp_path)
    colors = {d["color"] for d in pymupdf.open(out)[0].get_drawings() if d["color"]}
    assert colors == {(0.0, 0.0, 0.0)}


def test_dxf_through_the_api(client, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    f = upload(client, make_dxf(tmp_path / "nhà.dxf").read_bytes(), "nhà.dxf")
    assert f["mime"] == "image/vnd.dxf" and not f["extension_mismatch"]
    body = {
        "operation_id": "cad.dxf_convert",
        "file_ids": [f["file_id"]],
        "params": {"scale": "1:50"},
    }
    r = client.post("/api/jobs", json=body)
    assert r.status_code == 201, r.text
    job = _wait(client, r.json()["id"], timeout=30)
    assert job["status"] == "succeeded", job
    assert job["outputs"] == ["nhà.pdf"] and job["fidelity"]["ok"]
    assert client.get(f"/api/jobs/{job['id']}/download").content[:5] == b"%PDF-"
