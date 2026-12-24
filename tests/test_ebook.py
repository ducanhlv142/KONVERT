"""Ebook plugin. Calibre and Pandoc tests are skipped when the programs are not installed."""

from __future__ import annotations

import re
import struct
import unicodedata
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from core.adapters import calibre, officetext, pandoc
from core.detect import detect
from core.errors import OperationFailed, ValidationFailed
from tests.conftest import upload
from tests.test_api import _wait
from tests.test_pdf_ops import run

needs_calibre = pytest.mark.skipif(not calibre.available(), reason="Calibre not installed")
needs_pandoc = pytest.mark.skipif(not pandoc.available(), reason="Pandoc not installed")

TITLE = "Truyện thử nghiệm"
AUTHOR = "Nguyễn Văn A"
CHAPTERS = [
    ("Chương 1: Mặt bằng tầng trệt", ["Phòng ngủ rộng hai mươi mét vuông.", "Đường ống nước chạy dọc hành lang."]),
    ("Chương 2: Hợp đồng", ["Người thuê nhà phải trả tiền đúng hạn.", "Thủ tướng Chính phủ phê duyệt nghị quyết."]),
]  # fmt: skip
TRUTH = " ".join(w for h, ps in CHAPTERS for w in [h, *ps])  # the title is checked as metadata


def make_epub(path: Path, title: str = TITLE, author: str = AUTHOR) -> Path:
    """A small valid EPUB 3 written by hand, so the tests do not depend on another converter."""
    body = [
        f'<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"><head>'
        f"<title>{h}</title></head><body><h1>{h}</h1>{''.join(f'<p>{x}</p>' for x in ps)}</body></html>"
        for h, ps in CHAPTERS
    ]
    nav = (
        '<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml" '
        'xmlns:epub="http://www.idpf.org/2007/ops"><head><title>Mục lục</title></head><body>'
        '<nav epub:type="toc"><ol>'
        + "".join(f'<li><a href="c{i}.xhtml">{h}</a></li>' for i, (h, _) in enumerate(CHAPTERS))
        + "</ol></nav></body></html>"
    )
    opf = (
        '<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" '
        'version="3.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<dc:identifier id="id">urn:uuid:12345678-1234-1234-1234-123456789abc</dc:identifier>'
        f"<dc:title>{title}</dc:title><dc:creator>{author}</dc:creator><dc:language>vi</dc:language>"
        '<meta property="dcterms:modified">2026-01-01T00:00:00Z</meta></metadata><manifest>'
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
        + "".join(
            f'<item id="c{i}" href="c{i}.xhtml" media-type="application/xhtml+xml"/>'
            for i in range(len(CHAPTERS))
        )
        + "</manifest><spine>"
        + "".join(f'<itemref idref="c{i}"/>' for i in range(len(CHAPTERS)))
        + "</spine></package>"
    )
    container = (
        '<?xml version="1.0"?><container version="1.0" '
        'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
        '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
        "</rootfiles></container>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", container)
        zf.writestr("OEBPS/content.opf", opf)
        zf.writestr("OEBPS/nav.xhtml", nav)
        for i, page in enumerate(body):
            zf.writestr(f"OEBPS/c{i}.xhtml", page)
    return path


def to_cp1258(text: str) -> bytes:
    """Windows-1258 as old Vietnamese files have it: tone marks are separate characters."""
    out: list[str] = []
    for ch in unicodedata.normalize("NFD", text):
        if ch in "\u0302\u0306\u031b" and out:  # circumflex, breve, horn stay on the letter
            base = max(i for i, c in enumerate(out) if not unicodedata.combining(c))
            out[base] = unicodedata.normalize("NFC", out[base] + ch)
        else:
            out.append(ch)
    return "".join(out).encode("cp1258")


def words_of(path: Path) -> set[str]:
    from plugins.ebook import common

    ext = "htmlz" if path.suffix == ".htmlz" else detect(path, path.name).extension
    text = common.plain_text(path, "azw3" if ext == "mobi" else ext, path.parent / "w")
    assert text is not None
    return officetext.words(text)


def lost(path: Path) -> list[str]:
    return sorted(officetext.words(TRUTH) - words_of(path))


def test_formats_are_detected(tmp_path: Path) -> None:
    epub = make_epub(tmp_path / "a.epub")
    assert detect(epub).mime == "application/epub+zip"
    fb2 = tmp_path / "a.fb2"
    fb2.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<FictionBook><body/></FictionBook>', "utf-8"
    )
    assert detect(fb2).mime == "application/x-fictionbook+xml"
    mobi = tmp_path / "a.azw3"
    mobi.write_bytes(b"x" * 60 + b"BOOKMOBI" + b"\0" * 100)
    found = detect(mobi, "a.azw3")
    assert found.extension == "azw3" and not found.extension_mismatch


# --- Calibre --------------------------------------------------------------------------------------
@needs_calibre
@pytest.mark.parametrize(
    "target",
    ["mobi", "azw3", "fb2", "docx", "txt", "pdf", "rtf", "htmlz", "lit", "lrf", "pdb"],
)
def test_epub_keeps_every_vietnamese_word(tmp_path: Path, target: str) -> None:
    src = make_epub(tmp_path / "sách.epub")
    (out,), report = run("ebook.convert", [src], {"target": target}, tmp_path / "o")
    assert out.name == f"sách.{target}"
    assert lost(out) == [], lost(out)
    assert report.ok, report
    if target in ("mobi", "azw3", "fb2"):
        assert report.details["title"] == TITLE


def _palm(path: Path, text: bytes) -> Path:
    """The smallest uncompressed PalmDOC file."""
    first = 78 + 2 * 8
    header = struct.pack(">HHIHHHH", 1, 0, len(text), 1, 4096, 0, 0)
    table = struct.pack(">II", first, 0) + struct.pack(">II", first + len(header), 1)
    head = b"Sach".ljust(60, b"\0") + b"TEXtREAd" + b"\0" * 8 + struct.pack(">H", 2)
    path.write_bytes(head + table + header + text)
    return path


def test_encoding_of_palm_books(tmp_path: Path) -> None:
    from plugins.ebook import palm
    from plugins.ebook.common import reading_args

    new = _palm(tmp_path / "a.pdb", "Tiếng Việt ".encode())
    old = _palm(tmp_path / "b.pdb", "Caf\u00e9 fran\u00e7ais ".encode("cp1252"))
    assert detect(new, new.name).extension == "pdb"
    assert reading_args(new, "pdb") == ["--input-encoding", "utf-8"]
    assert reading_args(old, "pdb") == [] and reading_args(new, "mobi") == []
    assert palm.unpack(b"\x02\xc3\xb2ab\x80\x11\xe1").decode() == "òababab a"
    text = "Chương một: phở bò. " * 900
    palm.write(text, "Đường về nhà", made := tmp_path / "c.pdb")
    data = made.read_bytes()
    assert palm.beginning(data).decode() == text and data.startswith(b"Duong ve nha\0")
    assert detect(made, made.name).extension == "pdb"
    assert reading_args(made, "pdb") == ["--input-encoding", "utf-8"]


@needs_calibre
@pytest.mark.parametrize("via", ["mobi", "azw3", "fb2", "lit", "lrf", "pdb"])
def test_roundtrip_through_another_format(tmp_path: Path, via: str) -> None:
    (mid,), _ = run(
        "ebook.convert", [make_epub(tmp_path / "a.epub")], {"target": via}, tmp_path / "1"
    )
    (back,), report = run("ebook.convert", [mid], {"target": "epub"}, tmp_path / "2")
    assert lost(back) == [] and report.ok, report
    assert detect(back).mime == "application/epub+zip"


@needs_calibre
def test_old_vietnamese_text_file_encoding(tmp_path: Path) -> None:
    src = tmp_path / "cũ.txt"
    src.write_bytes(to_cp1258("Phòng ngủ rộng. Đường ống nước chạy dọc hành lang."))
    (out,), report = run("ebook.convert", [src], {"target": "epub"}, tmp_path / "o")
    assert {"phòng", "ngủ", "đường", "ống", "nước"} <= words_of(out), words_of(out)
    assert report.ok, report


@needs_calibre
def test_changed_title_is_reported(tmp_path: Path) -> None:
    from plugins.ebook import operations

    report = operations.FidelityReport()
    src, out = make_epub(tmp_path / "a.epub"), make_epub(tmp_path / "b.epub", title="Tên khác")
    operations._compare_titles(src, out, tmp_path / "w", report)
    assert not report.ok and "changed" in report.warnings[0]


@needs_calibre
def test_garbage_and_wrong_extension(tmp_path: Path) -> None:
    bad = tmp_path / "hỏng.epub"
    bad.write_bytes(b"not a book at all")
    with pytest.raises(OperationFailed, match="could not be converted"):
        run("ebook.convert", [bad], {"target": "mobi"}, tmp_path / "o")
    exe = tmp_path / "x.epub"
    exe.write_bytes(b"MZ" + b"\0" * 200)
    with pytest.raises(ValidationFailed, match="not a supported"):
        run("ebook.convert", [exe], {"target": "mobi"}, tmp_path / "p")


@needs_calibre
def test_timeout_stops_calibre(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from core.config import get_settings

    monkeypatch.setattr(get_settings(), "engine_timeout", 0.2)  # type: ignore[arg-type]
    with pytest.raises(OperationFailed, match="too long"):
        run("ebook.convert", [make_epub(tmp_path / "a.epub")], {"target": "pdf"}, tmp_path / "o")


# --- Pandoc ---------------------------------------------------------------------------------------
MARKDOWN = """---
title: Truyện thử nghiệm
author: Nguyễn Văn A
---

# Chương 1: Mặt bằng tầng trệt

Phòng ngủ rộng hai mươi mét vuông. Đường ống nước chạy dọc hành lang.

## Mục nhỏ

- Một
- Hai

# Chương 2: Hợp đồng

Người thuê nhà phải trả tiền đúng hạn. Thủ tướng Chính phủ phê duyệt nghị quyết.
"""


def opf_of(epub: Path) -> str:
    with zipfile.ZipFile(epub) as zf:
        name = next(n for n in zf.namelist() if n.endswith(".opf"))
        return zf.read(name).decode("utf-8")


@needs_pandoc
def test_markdown_to_epub_with_metadata_and_contents(tmp_path: Path) -> None:
    src = tmp_path / "truyện.md"
    src.write_text(MARKDOWN, encoding="utf-8")
    (out,), report = run("ebook.from_document", [src], {"author": "Tác giả khác"}, tmp_path / "o")
    opf = opf_of(out)
    assert "<dc:title" in opf and TITLE in opf and "Tác giả khác" in opf
    assert "<dc:language>vi</dc:language>" in opf
    with zipfile.ZipFile(out) as zf:
        names = zf.namelist()
        nav = zf.read(next(n for n in names if n.endswith("nav.xhtml"))).decode("utf-8")
    assert len([n for n in names if re.search(r"ch\d+\.xhtml$", n)]) == 2  # one file per chapter
    assert "Chương 2: Hợp đồng" in nav and "Mục nhỏ" in nav
    assert lost(out) == [] and report.ok, report


@needs_pandoc
def test_missing_title_falls_back_to_the_file_name(tmp_path: Path) -> None:
    src = tmp_path / "Bản thảo.md"
    src.write_text("# Một\n\nNội dung.\n", encoding="utf-8")
    (out,), _ = run("ebook.from_document", [src], {}, tmp_path / "o")
    assert "Bản thảo" in opf_of(out)


@needs_pandoc
def test_docx_to_epub_keeps_pictures_and_words(tmp_path: Path) -> None:
    import docx as python_docx

    pic = tmp_path / "p.png"
    Image.new("RGB", (80, 60), (200, 30, 30)).save(pic)
    doc = python_docx.Document()
    doc.core_properties.title = TITLE
    doc.add_heading("Chương 1: Mặt bằng tầng trệt", 1)
    doc.add_paragraph("Phòng ngủ rộng hai mươi mét vuông.")
    doc.add_picture(str(pic))
    doc.add_heading("Chương 2: Hợp đồng", 1)
    doc.add_paragraph("Người thuê nhà phải trả tiền đúng hạn.")
    src = tmp_path / "a.docx"
    doc.save(src)
    (out,), report = run("ebook.from_document", [src], {}, tmp_path / "o")
    with zipfile.ZipFile(out) as zf:
        assert any(n.endswith(".png") for n in zf.namelist())
    assert TITLE in opf_of(out) and report.ok, report


@needs_pandoc
def test_cover_picture(tmp_path: Path) -> None:
    src = tmp_path / "a.md"
    src.write_text(MARKDOWN, encoding="utf-8")
    cover = tmp_path / "bìa.png"
    Image.new("RGB", (600, 900), (30, 60, 120)).save(cover)
    (out,), report = run("ebook.from_document", [src, cover], {}, tmp_path / "o")
    assert 'properties="cover-image"' in opf_of(out) and report.details["cover"] is True
    with pytest.raises(ValidationFailed, match="one document"):
        run("ebook.from_document", [src, src], {}, tmp_path / "p")


@needs_pandoc
def test_document_cannot_pull_in_other_files_or_scripts(tmp_path: Path) -> None:
    secret = tmp_path / "secret.png"
    Image.new("RGB", (30, 30), (255, 0, 0)).save(secret)
    (tmp_path / "secret.txt").write_text("BÍ-MẬT-TUYỆT-ĐỐI", encoding="utf-8")
    html_doc = tmp_path / "a.html"
    html_doc.write_text(
        "<html><head><title>T</title></head><body><h1>Một</h1><p>Nội dung.</p>"
        '<img src="secret.png"><script>alert(1)</script><div onclick="x()">Chữ</div><a href="javascript:alert(3)">bấm</a><iframe src="secret.txt"></iframe>'
        "</body></html>",
        encoding="utf-8",
    )
    md = tmp_path / "b.md"
    md.write_text(
        '# Một\n\n![x](secret.png)\n\n<script>alert(2)</script>\n\n<div onclick="x()">Nội dung</div>\n',
        encoding="utf-8",
    )
    for src in (html_doc, md):
        (out,), report = run("ebook.from_document", [src], {}, tmp_path / src.stem)
        with zipfile.ZipFile(out) as zf:
            blob = b"".join(zf.read(n) for n in zf.namelist())
        assert "BÍ-MẬT" not in blob.decode("utf-8", "ignore")
        assert b"<script" not in blob and b"onclick" not in blob and b"javascript:" not in blob
        assert not any(n.endswith(".png") for n in zipfile.ZipFile(out).namelist())
    assert any("Pictures" in w for w in report.warnings) or src is md


# --- API ------------------------------------------------------------------------------------------
@needs_calibre
def test_ebook_through_the_api(client, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    f = upload(client, make_epub(tmp_path / "sách.epub").read_bytes(), "sách.epub")
    assert f["mime"] == "application/epub+zip" and not f["extension_mismatch"]
    body = {
        "operation_id": "ebook.convert",
        "file_ids": [f["file_id"]],
        "params": {"target": "txt"},
    }
    r = client.post("/api/jobs", json=body)
    assert r.status_code == 201, r.text
    job = _wait(client, r.json()["id"], timeout=60)
    assert job["status"] == "succeeded", job
    assert job["outputs"] == ["sách.txt"] and job["fidelity"]["ok"]
    assert "Mặt bằng" in client.get(f"/api/jobs/{job['id']}/download").content.decode("utf-8")
