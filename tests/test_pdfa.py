"""PDF to PDF/A: every result is checked with veraPDF, the reference validator."""

from __future__ import annotations

import re
from pathlib import Path

import pikepdf
import pymupdf
import pytest

from core.adapters import ghostscript, mupdf, verapdf
from core.errors import OperationFailed
from tests.conftest import upload
from tests.pdfkit import make_pdf, nfc, page_texts
from tests.test_api import _wait
from tests.test_pdf_ops import run

needs_tools = pytest.mark.skipif(
    not (ghostscript.available() and verapdf.available()),
    reason="Ghostscript and veraPDF are not installed",
)


def xmp(path: Path) -> str:
    with pikepdf.open(path) as pdf:
        return bytes(pdf.open_metadata().__str__().encode()).decode("utf-8", "replace")


@needs_tools
def test_ordinary_pdf_is_not_pdfa_before_and_is_after(tmp_path: Path) -> None:
    # three pages = sans, serif and monospace; every line only uses glyphs all three fonts have
    lines = ["Cộng hòa xã hội", "Độc lập – Tự do – Hạnh phúc", "Độc lập – Tự do – Hạnh phúc"]
    src = make_pdf(tmp_path / "bản.pdf", lines, fonts=True)
    assert not verapdf.validate(src, "2b").compliant  # the validator can say no
    (out,), report = run("pdf.to_pdfa", [src], {}, tmp_path)
    assert out.name == "bản_pdfa.pdf" and report.ok, report
    assert verapdf.validate(out, "2b").compliant
    assert report.details["compliant"] is True and report.details["level"] == "2b"
    # MuPDF reads the text through the file's own ToUnicode tables: "Đ" must still be "Đ".
    # (Ghostscript's text reader is not used here: version 10.02 prints "Đ" as U+0010 for
    # DejaVu Serif even though the file is right, which is why the operation uses two readers.)
    before, after = mupdf.all_text(src), mupdf.all_text(out)
    from collections import Counter

    lost = Counter(before.replace(" ", "")) - Counter(after.replace(" ", ""))
    gained = Counter(after.replace(" ", "")) - Counter(before.replace(" ", ""))
    assert not lost and not gained, f"LOST {dict(lost)} GAINED {dict(gained)} AFTER {after!r}"
    assert "Đ" in after and "\x10" not in after
    assert mupdf.unembedded_fonts(out) == []


@needs_tools
@pytest.mark.parametrize("level", ["1b", "2b", "3b"])
def test_every_level_passes_the_validator(tmp_path: Path, level: str) -> None:
    src = make_pdf(tmp_path / "a.pdf", ["Hà Nội – Đà Nẵng", "Phở bò Nguyễn Văn Ấn"], fonts=True)
    (out,), report = run("pdf.to_pdfa", [src], {"level": level}, tmp_path)
    assert report.ok, report
    assert verapdf.validate(out, level).compliant
    assert f"<pdfaid:part>{level[0]}</pdfaid:part>" in xmp(
        out
    ) or f'pdfaid:part="{level[0]}"' in xmp(out)


@needs_tools
def test_vietnamese_title_is_kept(tmp_path: Path) -> None:
    src = make_pdf(tmp_path / "a.pdf", 1, fonts=True)
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        pdf.docinfo["/Title"] = "Quyết định số 123 – Thành phố Hồ Chí Minh"
        pdf.save(src)
    (out,), _ = run("pdf.to_pdfa", [src], {}, tmp_path)
    doc = pymupdf.open(out)
    try:
        assert nfc(doc.metadata["title"]) == nfc("Quyết định số 123 – Thành phố Hồ Chí Minh")
    finally:
        doc.close()


def _transparent_page(path: Path) -> Path:
    doc = pymupdf.open()
    page = doc.new_page()
    page.draw_rect(
        pymupdf.Rect(50, 50, 300, 200), color=(0, 0, 1), fill=(1, 0, 0), fill_opacity=0.4
    )
    page.insert_text((60, 120), "Trong suot", fontsize=20)
    doc.save(path)
    doc.close()
    return path


@needs_tools
@pytest.mark.parametrize("level", ["2b", "3b"])
def test_transparency_keeps_its_text_where_the_standard_allows_it(
    tmp_path: Path, level: str
) -> None:
    src = _transparent_page(tmp_path / "t.pdf")
    (out,), report = run("pdf.to_pdfa", [src], {"level": level}, tmp_path)
    assert verapdf.validate(out, level).compliant and report.ok is True, report
    assert "Trong suot" in mupdf.all_text(out)


@needs_tools
def test_strict_level_that_flattens_transparency_is_called_out(tmp_path: Path) -> None:
    src = _transparent_page(tmp_path / "t.pdf")
    (out,), report = run("pdf.to_pdfa", [src], {"level": "1b"}, tmp_path)
    assert verapdf.validate(out, "1b").compliant  # valid PDF/A-1b ...
    assert report.ok is False  # ... but the report must not call it faithful
    assert any("Use level 2b" in w for w in report.warnings), report.warnings
    assert "Trong suot" not in mupdf.all_text(out)


@needs_tools
def test_attachments_and_javascript_are_removed_and_reported(tmp_path: Path) -> None:
    src = make_pdf(tmp_path / "a.pdf", 1, fonts=True)
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        pdf.attachments["note.txt"] = pikepdf.AttachedFileSpec(
            pdf, b"secret", mime_type="text/plain"
        )
        pdf.Root.OpenAction = pikepdf.Dictionary(
            S=pikepdf.Name.JavaScript, JS=pikepdf.String("app.alert('hi')")
        )
        pdf.save(src)
    (out,), report = run("pdf.to_pdfa", [src], {}, tmp_path)
    assert any("attached file" in w for w in report.warnings), report.warnings
    assert any("JavaScript" in w for w in report.warnings), report.warnings
    assert report.details["compliant"] is True
    with pikepdf.open(out) as pdf:
        assert len(pdf.attachments) == 0
        assert "/OpenAction" not in pdf.Root and b"alert" not in out.read_bytes()


@needs_tools
def test_unembedded_font_is_reported(tmp_path: Path) -> None:
    src = tmp_path / "h.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 100), "Plain ASCII text in Helvetica", fontname="helv")
    doc.save(src)
    doc.close()
    assert mupdf.unembedded_fonts(src) != []
    (out,), report = run("pdf.to_pdfa", [src], {}, tmp_path)
    assert any("not embedded" in w for w in report.warnings), report.warnings
    assert report.details["compliant"] is True and mupdf.unembedded_fonts(out) == []
    assert page_texts(out) == page_texts(src)


@needs_tools
def test_encrypted_and_damaged_files_are_refused(tmp_path: Path) -> None:
    plain = make_pdf(tmp_path / "a.pdf", 1)
    locked = tmp_path / "locked.pdf"
    with pikepdf.open(plain) as pdf:
        pdf.save(locked, encryption=pikepdf.Encryption(user="x", owner="y"))
    with pytest.raises(OperationFailed, match="password"):
        run("pdf.to_pdfa", [locked], {}, tmp_path)
    junk = tmp_path / "junk.pdf"
    junk.write_bytes(b"%PDF-1.7\nthis is not a pdf")
    with pytest.raises(OperationFailed):
        run("pdf.to_pdfa", [junk], {}, tmp_path)


def test_without_validator_the_result_is_not_called_verified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not ghostscript.available():
        pytest.skip("Ghostscript is not installed")
    monkeypatch.setattr(verapdf, "available", lambda: False)
    src = make_pdf(tmp_path / "a.pdf", 1, fonts=True)
    (_out,), report = run("pdf.to_pdfa", [src], {}, tmp_path)
    assert not report.ok and report.details["validated"] is False
    assert any("could not be checked" in w for w in report.warnings)


def test_definition_survives_a_vietnamese_title() -> None:
    text = ghostscript._definition("Nguyễn Văn Ấn", "2b", "C:/x (1)/icc.icc")
    assert re.search(r"/Title <FEFF[0-9A-F]+>", text) and text.isascii()


@needs_tools
def test_pdfa_through_the_api(client, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    f = upload(client, make_pdf(tmp_path / "a.pdf", 2, fonts=True).read_bytes(), "hồ sơ.pdf")
    body = {"operation_id": "pdf.to_pdfa", "file_ids": [f["file_id"]], "params": {"level": "2b"}}
    r = client.post("/api/jobs", json=body)
    assert r.status_code == 201, r.text
    job = _wait(client, r.json()["id"], timeout=90)
    assert job["status"] == "succeeded" and job["fidelity"]["ok"], job
    assert job["outputs"] == ["hồ sơ_pdfa.pdf"]


@needs_tools
def test_level_3b_keeps_an_attachment_but_the_validator_decides(tmp_path: Path) -> None:
    src = make_pdf(tmp_path / "a.pdf", 1, fonts=True)
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        pdf.attachments["note.txt"] = pikepdf.AttachedFileSpec(
            pdf, b"hello", mime_type="text/plain"
        )
        pdf.save(src)
    (out,), report = run("pdf.to_pdfa", [src], {"level": "3b"}, tmp_path)
    with pikepdf.open(out) as pdf:
        assert len(pdf.attachments) == 1  # kept, not silently dropped
    assert report.details["compliant"] in (True, False)  # whatever veraPDF says is reported
    assert report.ok is report.details["compliant"], report


def _dejavu_mono() -> Path | None:
    for folder in ("/usr/share/fonts/truetype/dejavu", "C:/Windows/Fonts"):
        font = Path(folder) / "DejaVuSansMono.ttf"
        if font.is_file():
            return font
    return None


@needs_tools
@pytest.mark.skipif(_dejavu_mono() is None, reason="DejaVu Sans Mono not installed")
def test_a_font_without_the_glyph_cannot_become_pdfa(tmp_path: Path) -> None:
    # DejaVu Sans Mono has no "ẵ": the original already shows a box there (.notdef), which
    # PDF/A forbids. The result must be reported as not compliant, not as done.
    font = _dejavu_mono()
    assert font is not None
    src = tmp_path / "box.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_font(fontname="M", fontfile=str(font))
    page.insert_text((72, 100), "Đà Nẵng", fontname="M", fontsize=14)
    doc.save(src)
    doc.close()
    (_out,), report = run("pdf.to_pdfa", [src], {}, tmp_path)
    assert report.ok is False and report.details["compliant"] is False, report
    assert any("does not meet PDF/A-2b" in w for w in report.warnings), report.warnings
