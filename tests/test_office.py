from __future__ import annotations

import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pymupdf
import pytest

from core.detect import detect
from core.errors import OperationFailed, ValidationFailed
from tests.officekit import VI_PARAS, make_docx, make_pptx, make_xlsx
from tests.pdfkit import make_pdf, nfc, page_texts
from tests.samplekit import sample
from tests.test_pdf_ops import run

pytestmark = pytest.mark.skipif(not shutil.which("soffice"), reason="LibreOffice not installed")


def _text(path: Path) -> str:
    return " ".join(page_texts(path))


def test_docx_to_pdf_keeps_vietnamese_text_in_default_fonts(tmp_path: Path) -> None:
    """Regression: Cambria→Caladea lacks many Vietnamese glyphs; words were split per glyph."""
    src = make_docx(tmp_path / "báo cáo.docx")  # python-docx default body font = Cambria
    (out,), report = run("office.to_pdf", [src], {}, tmp_path)
    text = _text(out)
    for line in VI_PARAS:
        assert nfc(line) in text, line
    assert "Chi phí quản lý 320.000" in text.replace("  ", " ") or "Chi phí quản lý" in text
    assert report.ok, report
    assert report.details["missing_words_ratio"] == 0
    assert out.name == "báo cáo.pdf"


@pytest.mark.parametrize("font", ["Arial", "Times New Roman", "Calibri", "Courier New"])
def test_common_fonts_keep_vietnamese_words_intact(tmp_path: Path, font: str) -> None:
    (out,), report = run("office.to_pdf", [make_docx(tmp_path / "x.docx", font)], {}, tmp_path)
    assert nfc(VI_PARAS[0]) in _text(out) and report.ok, (font, report)


def test_xlsx_multiple_sheets_to_pdf(tmp_path: Path) -> None:
    (out,), report = run("office.to_pdf", [make_xlsx(tmp_path / "bảng.xlsx")], {}, tmp_path)
    text = _text(out)
    assert "Phở bò Hà Nội" in text and "Nguyên liệu" in text  # both sheets are present
    assert report.ok and report.details["pages"] >= 2


def test_pptx_to_pdf_one_page_per_slide(tmp_path: Path) -> None:
    (out,), report = run("office.to_pdf", [make_pptx(tmp_path / "kh.pptx")], {}, tmp_path)
    texts = page_texts(out)
    assert (
        len(texts) == 2
        and "Kế hoạch kinh doanh năm 2027" in texts[0]
        and "Nguồn nhân lực" in texts[1]
    )
    assert report.ok


_WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml."
_SHOW = "application/vnd.openxmlformats-officedocument.presentationml."


@pytest.mark.parametrize(
    ("ext", "old", "new"),
    [
        ("docm", _WORD + "document", "application/vnd.ms-word.document.macroEnabled"),
        ("dotx", _WORD + "document", _WORD + "template"),
        ("dotm", _WORD + "document", "application/vnd.ms-word.template.macroEnabledTemplate"),
        ("xlsm", "openxmlformats-officedocument.spreadsheetml.sheet.main",
         "ms-excel.sheet.macroEnabled.main"),
        ("pptm", _SHOW + "presentation", "application/vnd.ms-powerpoint.presentation.macroEnabled"),
        ("ppsx", _SHOW + "presentation", _SHOW + "slideshow"),
        ("potx", _SHOW + "presentation", _SHOW + "template"),
    ],
)  # fmt: skip
def test_files_with_macros_and_templates(tmp_path: Path, ext: str, old: str, new: str) -> None:
    make = {"d": make_docx, "x": make_xlsx, "p": make_pptx}[ext[0]]
    plain = make(tmp_path / f"a.{ {'d': 'docx', 'x': 'xlsx', 'p': 'pptx'}[ext[0]] }")
    src = tmp_path / f"mẫu.{ext}"
    with zipfile.ZipFile(plain) as zin, zipfile.ZipFile(src, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info)
            if info.filename == "[Content_Types].xml":
                assert old.encode() in data
                data = data.replace(old.encode(), new.encode())
            zout.writestr(info, data)
    found = detect(src, src.name)
    assert found.extension == plain.suffix[1:] and not found.extension_mismatch
    (out,), report = run("office.to_pdf", [src], {}, tmp_path / "o")
    assert report.ok and report.details["missing_words_ratio"] == 0, report
    assert out.name == "mẫu.pdf"


def test_office_to_office_roundtrips(tmp_path: Path) -> None:
    docx = make_docx(tmp_path / "a.docx", "Arial")
    (odt,), _ = run("office.convert", [docx], {"target": "odt"}, tmp_path / "1")
    (doc,), _ = run("office.convert", [odt], {"target": "doc"}, tmp_path / "2")
    (back,), _ = run(
        "office.convert", [doc], {"target": "docx"}, tmp_path / "3"
    )  # legacy .doc → docx
    from core.adapters import officetext

    assert nfc(VI_PARAS[0]) in nfc(officetext.source_text(back, "docx") or "")

    (xls,), _ = run(
        "office.convert", [make_xlsx(tmp_path / "b.xlsx")], {"target": "xls"}, tmp_path / "4"
    )
    (xlsx,), _ = run("office.convert", [xls], {"target": "xlsx"}, tmp_path / "5")
    assert "Phở bò Hà Nội" in (officetext.source_text(xlsx, "xlsx") or "")

    (ppt,), _ = run(
        "office.convert", [make_pptx(tmp_path / "c.pptx")], {"target": "ppt"}, tmp_path / "6"
    )
    (pdf,), _ = run("office.to_pdf", [ppt], {}, tmp_path / "7")
    assert "Kế hoạch kinh doanh" in _text(pdf)


def test_a_damaged_file_that_libreoffice_repairs_is_reported(tmp_path: Path) -> None:
    good, bad = make_xlsx(tmp_path / "good.xlsx"), tmp_path / "bad.xlsx"
    with zipfile.ZipFile(good) as src, zipfile.ZipFile(bad, "w") as dst:
        for info in src.infolist():
            data = src.read(info)
            dst.writestr(info, data[:-60] if info.filename == "xl/workbook.xml" else data)
    try:
        _, report = run("office.to_pdf", [bad], {}, tmp_path)
    except (OperationFailed, ValidationFailed):
        return  # refusing it is fine too
    assert not report.ok and any("was not compared" in w for w in report.warnings), report


def test_text_of_a_document_that_ends_with_a_table(tmp_path: Path) -> None:
    """LibreOffice repeated the last cell until the disk was full."""
    import docx

    doc = docx.Document()
    doc.add_paragraph("Bảng giá")
    table = doc.add_table(2, 2)
    for i, words in enumerate(("Phở bò", "55000", "Bún chả", "45000")):
        table.cell(i // 2, i % 2).text = words
    doc.save(str(tmp_path / "t.docx"))
    (txt,), report = run("office.convert", [tmp_path / "t.docx"], {"target": "txt"}, tmp_path)
    text = txt.read_text(encoding="utf-8-sig")
    assert (
        text.split() == ["Bảng", "giá", "Phở", "bò", "55000", "Bún", "chả", "45000"] and report.ok
    )


def test_a_result_that_never_ends_is_stopped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from core.adapters import soffice

    monkeypatch.setattr(soffice, "_ENOUGH", -(10**12))  # anything is too much
    monkeypatch.setattr(soffice, "_LOOK_EVERY", 0.02)  # a small file takes less than a second
    with pytest.raises(OperationFailed, match="grew without end"):
        run("office.convert", [make_docx(tmp_path / "a.docx")], {"target": "odt"}, tmp_path)


@pytest.mark.parametrize(
    ("name", "target", "words"),
    [
        ("apple 2009.pages", "docx", "Document Liberation"), ("apple 2013.pages", "docx", "A5 page"),
        ("apple 2013.numbers", "xlsx", "Groceries"), ("apple 2018.key", "pptx", "LIBREOFFICE 6.2"),
        ("apple 2013.numbers", "ods", "Groceries"), ("apple 2018.key", "odp", "LIBREOFFICE 6.2"),
        ("apple 2013.pages", "odt", "A5 page"),
        ("letter.wpd", "docx", "FURTHER"),
    ],
)  # fmt: skip
def test_apple_and_wordperfect_files(tmp_path: Path, name: str, target: str, words: str) -> None:
    from core.adapters import officetext

    src = sample(name, tmp_path)
    (out,), report = run("office.convert", [src], {"target": target}, tmp_path / "1")
    assert words.lower() in (officetext.every_text(out) or "").lower()
    (pdf,), pdf_report = run("office.to_pdf", [src], {}, tmp_path / "2")
    with pymupdf.open(pdf) as doc:
        assert words.lower() in " ".join(" ".join(p.get_text() for p in doc).split()).lower()
    charts = ["1 charts could not be read and are missing in the result."]
    assert report.warnings == pdf_report.warnings == (charts if "numbers" in name else [])
    if name != "letter.wpd":
        assert report.details["missing_words_ratio"] == 0
        maker = "Pages" if name == "apple 2009.pages" else "LibreOffice"
        assert pdf_report.details["made_by"] == maker


def test_only_fitting_targets_are_offered_for_apple_files(tmp_path: Path) -> None:
    src = sample("apple 2013.numbers", tmp_path)
    with pytest.raises(ValidationFailed, match="can only be converted to"):
        run("office.convert", [src], {"target": "docx"}, tmp_path / "1")


def test_files_with_a_password_are_refused_with_the_reason(tmp_path: Path) -> None:
    locked = tmp_path / "a.pages"
    with zipfile.ZipFile(locked, "w") as new:
        new.writestr("index.xml", b"\x8f\x11\x02 not readable")
    with pytest.raises(ValidationFailed, match="Remove the password in Pages"):
        run("office.to_pdf", [locked], {}, tmp_path / "1")
    modern = tmp_path / "b.key"
    with zipfile.ZipFile(modern, "w") as new:
        new.writestr("Index/Slide.iwa", b"x")
        new.writestr(".iwph", b"hint")
    with pytest.raises(ValidationFailed, match="Remove the password in Keynote"):
        run("office.to_pdf", [modern], {}, tmp_path / "2")


def test_web_page_to_rtf(tmp_path: Path) -> None:
    page = tmp_path / "a.html"
    page.write_text(f"<meta charset=utf-8><h1>Tin</h1><p>{VI_PARAS[0]}</p>", encoding="utf-8")
    (rtf,), _ = run("office.convert", [page], {"target": "rtf"}, tmp_path / "1")
    (txt,), _ = run("office.convert", [rtf], {"target": "txt"}, tmp_path / "2")
    assert nfc(VI_PARAS[0]) in nfc(txt.read_text(encoding="utf-8-sig"))


def test_xlsx_to_csv_is_utf8(tmp_path: Path) -> None:
    (csv,), _ = run("office.convert", [make_xlsx(tmp_path / "b.xlsx")], {"target": "csv"}, tmp_path)
    assert "Phở bò Hà Nội,12,55000" in csv.read_text(encoding="utf-8")


def test_rejects_wrong_family_and_same_format(tmp_path: Path) -> None:
    docx = make_docx(tmp_path / "a.docx")
    with pytest.raises(ValidationFailed, match="can only be converted to"):
        run("office.convert", [docx], {"target": "xlsx"}, tmp_path / "1")
    with pytest.raises(ValidationFailed, match="already"):
        run("office.convert", [docx], {"target": "docx"}, tmp_path / "2")
    junk = tmp_path / "x.docx"
    junk.write_bytes(b"not a document at all")
    with pytest.raises((OperationFailed, ValidationFailed)):
        run("office.to_pdf", [junk], {}, tmp_path / "3")


def test_batch_gives_each_file_its_own_result_and_unique_names(tmp_path: Path) -> None:
    a, b = tmp_path / "a" / "same.docx", tmp_path / "b" / "same.docx"
    a.parent.mkdir()
    b.parent.mkdir()
    make_docx(a)
    make_docx(b, "Arial")
    x = make_xlsx(tmp_path / "other.xlsx")
    outs, report = run("office.to_pdf", [a, b, x], {}, tmp_path / "o")
    assert sorted(o.name for o in outs) == ["other.pdf", "same (2).pdf", "same.pdf"]
    assert report.ok and set(report.details) == {"same.docx", "other.xlsx"} | {"same.docx"}


def test_batch_error_names_the_failing_file(tmp_path: Path) -> None:
    good = make_docx(tmp_path / "good.docx")
    bad = tmp_path / "bad.docx"
    bad.write_bytes(b"garbage")
    with pytest.raises((OperationFailed, ValidationFailed), match="bad.docx"):
        run("office.to_pdf", [good, bad], {}, tmp_path / "o")


def _processes_mentioning(path: Path) -> list[str]:
    """Ids of running processes whose command line contains `path` (in any slash style)."""
    if sys.platform != "win32":
        cmd = ["pgrep", "-f", str(path)]
    else:  # the folder name is enough, and survives the file:/// form LibreOffice is given
        script = (
            "Get-CimInstance Win32_Process | Where-Object { $_.ProcessId -ne $PID -and "
            f"$_.CommandLine -like '*{path.name}*' }} | ForEach-Object ProcessId"
        )
        cmd = ["powershell", "-NoProfile", "-Command", script]
    return subprocess.run(cmd, capture_output=True, text=True).stdout.split()  # noqa: S603


def test_timeout_kills_libreoffice(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from core.config import get_settings

    monkeypatch.setattr(get_settings(), "engine_timeout", 0.05)  # type: ignore[arg-type]
    with pytest.raises(OperationFailed, match="too long"):
        run("office.to_pdf", [make_docx(tmp_path / "a.docx")], {}, tmp_path)
    leftovers = _processes_mentioning(tmp_path)
    assert leftovers == []  # no orphaned soffice processes


def test_profile_disables_macros_and_link_updates(tmp_path: Path) -> None:
    from core.adapters.soffice import _write_profile

    _write_profile(tmp_path)
    xcu = (tmp_path / "user" / "registrymodifications.xcu").read_text()
    assert (
        "DisableMacrosExecution" in xcu
        and "<value>3</value>" in xcu
        and "BlockUntrustedRefererLinks" in xcu
    )


# --- PDF → DOCX / text --------------------------------------------------------------------
def test_pdf_to_docx_keeps_vietnamese_words(tmp_path: Path) -> None:
    src = make_pdf(tmp_path / "tài liệu.pdf", 2, fonts=True)
    (out,), report = run("pdf.to_docx", [src], {}, tmp_path)
    from core.adapters import officetext

    text = nfc(officetext.source_text(out, "docx") or "")
    assert "Cộng hòa xã hội chủ nghĩa Việt Nam" in text and "Độc lập – Tự do – Hạnh phúc" in text
    assert out.name == "tài liệu.docx" and report.ok, report


def test_docx_pdf_docx_roundtrip_with_table(tmp_path: Path) -> None:
    (pdf,), _ = run(
        "office.to_pdf", [make_docx(tmp_path / "a.docx", "Arial", grid=True)], {}, tmp_path / "1"
    )
    (docx,), report = run("pdf.to_docx", [pdf], {}, tmp_path / "2")
    import docx as python_docx

    d = python_docx.Document(str(docx))
    cells = {c.text.strip() for t in d.tables for r in t.rows for c in r.cells}
    assert {"Khoản mục", "Số tiền", "Doanh thu"} <= {nfc(c) for c in cells}, cells
    assert report.ok, report


def test_pdf_to_docx_warns_for_scans(tmp_path: Path) -> None:
    from tests.pdfkit import make_scan_pdf

    (_out,), report = run("pdf.to_docx", [make_scan_pdf(tmp_path / "scan.pdf", 1)], {}, tmp_path)
    assert not report.ok and "OCR" in report.warnings[0]


def test_pdf_to_text_and_html(tmp_path: Path) -> None:
    src = make_pdf(tmp_path / "x.pdf", ["Phở bò – Hà Nội", "Bún chả Đà Nẵng"], fonts=True)
    (txt,), _ = run("pdf.to_text", [src], {"format": "txt"}, tmp_path / "t")
    assert nfc(txt.read_text(encoding="utf-8")) == "Phở bò – Hà Nội Bún chả Đà Nẵng"
    (html,), _ = run("pdf.to_text", [src], {"format": "html", "pages": "2"}, tmp_path / "h")
    import html as htmllib

    # Some fonts (Arial on Windows) map the space glyph to a no-break space.
    body = htmllib.unescape(html.read_text(encoding="utf-8")).replace("\xa0", " ")
    assert 'id="page-2"' in body and "Bún chả Đà Nẵng" in body and "Phở" not in body


def test_the_words_of_opendocument_files_are_read_in_order(tmp_path: Path) -> None:
    from core.adapters import officetext

    text = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
    path = tmp_path / "a.odt"
    with zipfile.ZipFile(path, "w") as package:
        package.writestr(
            "content.xml",
            f'<a xmlns:text="{text}"><text:h>Đề mục</text:h><text:p>Đư<text:span>ờ<text:span>n'
            "</text:span>g</text:span> về<text:s/>nhà<text:tab/>xa</text:p></a>",
        )
    assert officetext.every_text(path) == "Đề mục\nĐường về nhà xa"
    with zipfile.ZipFile(tmp_path / "b.zip", "w") as package:
        package.writestr("x.txt", "x")
    assert officetext.every_text(tmp_path / "b.zip") is None
