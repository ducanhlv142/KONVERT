"""Old Vietnamese CAD fonts (TCVN3, VNI-Windows): text must come out as the same letters."""

from __future__ import annotations

from pathlib import Path

import ezdxf
import pymupdf
import pytest

from plugins.cad import legacy_vn, render
from plugins.cad.legacy_vn_tables import TCVN3, VNI
from tests.test_pdf_ops import run

# Written down from well-known examples of each encoding, not produced by our own tables.
TCVN3_WORDS = [
    ("Hµ Néi", "Hà Nội"),
    ("ViÖt Nam", "Việt Nam"),
    ("Thµnh phè Hå ChÝ Minh", "Thành phố Hồ Chí Minh"),
    ("§µ N½ng", "Đà Nẵng"),
]
VNI_WORDS = [
    ("Haø Noäi", "Hà Nội"),
    ("Vieät Nam", "Việt Nam"),
    ("Thaønh phoá Hoà Chí Minh", "Thành phố Hồ Chí Minh"),
    ("Ñaø Naüng", "Đà Nẵng"),
]


@pytest.mark.parametrize(("old", "new"), TCVN3_WORDS)
def test_tcvn3_words(old: str, new: str) -> None:
    assert legacy_vn._tcvn3(old, "cp1252", capitals=False) == new


def test_tcvn3_capitals_font_reads_the_same_codes_as_capitals() -> None:
    assert legacy_vn._tcvn3("HµNéi", "cp1252", capitals=True) == "HÀNỘI"


@pytest.mark.parametrize(("old", "new"), VNI_WORDS)
def test_vni_words(old: str, new: str) -> None:
    assert legacy_vn._vni(old, "cp1252") == new


def test_vni_capital_with_tone() -> None:
    assert legacy_vn._vni("HAØ NOÄI", "cp1252") == "HÀ NỘI"


def test_tables_cover_every_vietnamese_letter_once() -> None:
    letters = {c for pair in TCVN3.values() for c in pair} | set(VNI.values())
    for ch in "ăâđêôơưÁẮẤẾỐỚÝỴẠặậệộợự":
        assert ch in letters, ch
    assert len(set(VNI.values())) == len(VNI) == 134  # 67 letters in two cases
    # every lowercase Vietnamese letter has its own TCVN3 code
    lowers = {pair[0] for pair in TCVN3.values()}
    assert len(lowers) == len(TCVN3)


def test_font_kind() -> None:
    assert legacy_vn.font_kind(".VnArial.ttf") == "tcvn3"
    assert legacy_vn.font_kind(".VnTimeH") == "tcvn3-caps"
    assert legacy_vn.font_kind("VNI-Times") == "vni"
    assert legacy_vn.font_kind("arial.ttf") is None
    assert legacy_vn.font_kind("") is None


def test_real_unicode_text_in_an_old_style_is_left_alone() -> None:
    doc = ezdxf.new("R2018")
    doc.styles.add("TCVN", font=".VnArial.ttf")
    doc.modelspace().add_text("Phòng ngủ", dxfattribs={"style": "TCVN"})
    done = legacy_vn.convert_document(doc)
    assert (done.converted, done.kept) == (0, 1)
    assert next(iter(doc.modelspace())).dxf.text == "Phòng ngủ"


def _mtext(text: str, font: str) -> tuple[str, legacy_vn.Conversion]:
    doc = ezdxf.new("R2018")
    doc.styles.add("S", font=font)
    entity = doc.modelspace().add_mtext(text, dxfattribs={"style": "S"})
    done = legacy_vn.convert_document(doc)
    return entity.text, done


def test_capitals_font_keeps_mtext_formatting_codes() -> None:
    text, done = _mtext(r"\pxqc;\H0.7x;Hµ Néi\Pmat bang {\C1;cöa}", ".VnTimeH.ttf")
    assert text == r"\pxqc;\H0.7x;HÀ NỘI\PMAT BANG {\C1;CỬA}"
    assert done.converted == 1 and done.capitals_by_name


def test_font_chosen_inside_mtext() -> None:
    old = r"café {\f.VnTime|b0|i0|c0|p18;Hµ Néi} café {\fVNI-Times|b0;Haø Noäi}"
    text, done = _mtext(old, "arial.ttf")
    assert text == r"café {\fArial|b0|i0|c0|p18;Hà Nội} café {\fArial|b0;Hà Nội}"
    assert (done.converted, done.kept) == (1, 0)


def test_dimension_text_is_converted_where_it_is_drawn() -> None:
    doc = ezdxf.new("R2018", setup=True)
    doc.styles.add("TCVN", font=".VnArial.ttf")
    dim = doc.modelspace().add_linear_dim(
        base=(0, 2), p1=(0, 0), p2=(3, 0), text="Hµ Néi", override={"dimtxsty": "TCVN"}
    )
    dim.render()
    legacy_vn.convert_document(doc)
    block = doc.blocks.get(dim.dimension.dxf.geometry)
    assert any("Hà Nội" in e.text for e in block.query("MTEXT"))


def test_old_code_page_file(tmp_path: Path) -> None:
    """R2000 files store single bytes (ANSI_1252), like the drawings these fonts come from."""
    doc = ezdxf.new("R2000")
    doc.styles.add("TCVN", font=".VnArial.ttf")
    doc.modelspace().add_text("ThiÕt kÕ ®­êng èng n­íc", dxfattribs={"style": "TCVN"})
    doc.saveas(tmp_path / "a.dxf")
    assert "®\xadêng".encode("cp1252") in (tmp_path / "a.dxf").read_bytes()
    loaded = render.load(tmp_path / "a.dxf")
    legacy_vn.convert_document(loaded)
    assert next(iter(loaded.modelspace())).dxf.text == "Thiết kế đường ống nước"


def _drawing(path: Path, texts: list[tuple[str, str, str]], fonts: dict[str, str]) -> Path:
    """texts are (style, text, kind) with kind "text" or "mtext"."""
    doc = ezdxf.new("R2018")
    for name, font in fonts.items():
        doc.styles.add(name, font=font)
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (4000, 0), (4000, 3000), (0, 3000)], close=True)
    for n, (style, text, kind) in enumerate(texts):
        at = (100, 2600 - n * 500)
        if kind == "text":
            msp.add_text(text, height=200, dxfattribs={"style": style, "insert": at})
        else:
            msp.add_mtext(text, dxfattribs={"style": style, "insert": at, "char_height": 200})
    doc.saveas(path)
    return path


def _pixels(pdf: Path) -> bytes:
    return pymupdf.open(pdf)[0].get_pixmap(dpi=100).samples


def test_dxf_with_old_fonts_looks_like_the_same_drawing_in_unicode(tmp_path: Path) -> None:
    old = _drawing(
        tmp_path / "old.dxf",
        [
            ("TCVN", "Hµ Néi", "text"),
            ("TCVNH", "Hµ Néi", "text"),
            ("VNI", "Thaønh phoá", "text"),
            ("VNI", "Vieät Nam", "mtext"),
        ],
        {"TCVN": ".VnArial.ttf", "TCVNH": ".VnArialH.ttf", "VNI": "VNI-Times"},
    )
    ref = _drawing(
        tmp_path / "ref.dxf",
        [
            ("U", "Hà Nội", "text"),
            ("U", "HÀ NỘI", "text"),
            ("U", "Thành phố", "text"),
            ("U", "Việt Nam", "mtext"),
        ],
        {"U": "arial.ttf"},
    )
    (old_pdf,), old_report = run("cad.dxf_convert", [old], {}, tmp_path / "o")
    (ref_pdf,), ref_report = run("cad.dxf_convert", [ref], {}, tmp_path / "r")
    assert old_report.ok, old_report.warnings
    assert any(w.startswith("Converted 4 text") for w in old_report.warnings)
    assert not any("could not" in w for w in old_report.warnings)
    assert ref_report.ok, ref_report.warnings
    assert _pixels(old_pdf) == _pixels(ref_pdf), "converted text must draw like real Unicode text"


def test_conversion_can_be_switched_off(tmp_path: Path) -> None:
    src = _drawing(tmp_path / "old.dxf", [("TCVN", "Hµ Néi", "text")], {"TCVN": ".VnArial.ttf"})
    (pdf,), report = run(
        "cad.dxf_convert", [src], {"convert_vietnamese_fonts": False}, tmp_path / "a"
    )
    ref = _drawing(tmp_path / "ref.dxf", [("U", "Hà Nội", "text")], {"U": "arial.ttf"})
    (ref_pdf,), _ = run("cad.dxf_convert", [ref], {}, tmp_path / "b")
    assert _pixels(pdf) != _pixels(ref_pdf)
    assert not report.ok and any("conversion is off" in w for w in report.warnings)
