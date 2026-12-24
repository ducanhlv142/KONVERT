"""Markdown, HTML, LaTeX, notebooks… through Pandoc."""

from __future__ import annotations

import base64
import io
import json
import re
import zipfile
from pathlib import Path

import docx
import pytest
from PIL import Image

from core.adapters import mupdf, pandoc, soffice
from core.detect import detect
from core.errors import ValidationFailed
from core.textfiles import read_text
from plugins.markup.operations import load, shape, text_of
from tests.test_pdf_ops import run

pytestmark = pytest.mark.skipif(not pandoc.available(), reason="Pandoc not installed")


def _png(color: str = "#7357ff") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 20), color).save(buf, "PNG")
    return buf.getvalue()


PICTURE = "data:image/png;base64," + base64.b64encode(_png()).decode()
MARKDOWN = f"""---
title: Báo cáo quý
---
# Chương một

Dòng đầu<br>dòng hai, H<sub>2</sub>O và **chữ đậm** với `mã lệnh`[^1].

Công thức $E=mc^2$ và [liên kết](https://example.com/trang).

## Bảng số liệu

| Tên hàng | Số lượng |
|:---------|---------:|
| Phở bò   |       12 |
| Bún chả  |        7 |

<table><tr><td>ô viết bằng HTML</td></tr></table>

![biểu đồ]({PICTURE})

```python
print("xin chào")
```

- [x] đã xong
- còn lại

[^1]: Ghi chú ở chân trang.
"""


def _md(tmp: Path, text: str = MARKDOWN, name: str = "báo cáo.md") -> Path:
    path = tmp / name
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize("target", ["docx", "odt", "html", "rst", "org", "tex", "ipynb"])
def test_markdown_keeps_words_and_structure(tmp_path: Path, target: str) -> None:
    src = _md(tmp_path)
    outs, report = run("markup.convert", [src], {"target": target}, tmp_path)
    # Notebooks have no footnotes, and the report must say so.
    expected = ["Only 0 of 1 footnotes were kept."] if target == "ipynb" else []
    assert report.warnings == expected, report
    assert detect(outs[0], outs[0].name).extension == target
    assert report.details["headings"] == 2 and report.details["tables"] == 2
    assert report.details["formulas"] == 1 and report.details["footnotes"] == 1
    if target in ("rst", "org", "tex"):  # text formats get the picture as a file beside them
        assert outs[1].read_bytes() == _png() and outs[1].name == "báo_cáo_1.png"
        assert "báo_cáo_1.png" in outs[0].read_text(encoding="utf-8")


@pytest.mark.parametrize("target", ["typ", "adoc", "wiki", "txt", "rtf", "pptx"])
def test_other_targets_keep_the_words(tmp_path: Path, target: str) -> None:
    outs, report = run("markup.convert", [_md(tmp_path)], {"target": target}, tmp_path)
    assert report.ok and report.details["words_missing"] <= 0.02, report
    assert outs[0].stat().st_size > 100


def test_word_file_has_real_word_features(tmp_path: Path) -> None:
    (out,), _ = run("markup.convert", [_md(tmp_path)], {"target": "docx"}, tmp_path)
    document = docx.Document(str(out))
    styles = {p.text: p.style.name for p in document.paragraphs}
    assert styles["Chương một"] == "Heading 1" and styles["Bảng số liệu"] == "Heading 2"
    assert [c.text for c in document.tables[0].rows[1].cells] == ["Phở bò", "12"]
    with zipfile.ZipFile(out) as zf:
        body = zf.read("word/document.xml").decode("utf-8")
        assert "<m:oMath" in body  # an editable formula, not a picture
        assert [zf.read(n) for n in zf.namelist() if n.startswith("word/media/")] == [_png()]


@pytest.mark.skipif(not soffice.available(), reason="LibreOffice not installed")
def test_markdown_to_pdf(tmp_path: Path) -> None:
    params = {"target": "pdf", "toc": True}
    (out,), report = run("markup.convert", [_md(tmp_path)], params, tmp_path)
    assert out.name == "báo cáo.pdf" and report.ok, report
    text = mupdf.all_text(out)
    assert "Công thức" in text and "chữ đậm với mã lệnh" in " ".join(text.split())
    assert "Mục lục" in text
    with mupdf.open_doc(out) as doc:
        fonts = {f[3].split("+")[-1].split("-")[0] for page in doc for f in page.get_fonts()}
        assert (round(doc[0].rect.width), round(doc[0].rect.height)) == (595, 842)  # A4
    assert not fonts & {"BodoniMTBlack", "SegoeUI", "Aptos"}, fonts


@pytest.mark.skipif(not soffice.available(), reason="LibreOffice not installed")
def test_contents_of_a_pdf_have_the_right_pages(tmp_path: Path) -> None:
    chapters = [
        f"# Chương {i}\n\n" + "Một đoạn văn dài. " * 260 + "\n\n## Mục nhỏ\n\nHết.\n"
        for i in range(1, 7)
    ]
    src = _md(tmp_path, "\n".join(chapters))
    params = {"target": "pdf", "toc": True, "numbered": True}
    (out,), report = run("markup.convert", [src], params, tmp_path)
    assert report.ok, report
    with mupdf.open_doc(out) as doc:
        lines = [" ".join(line.split()) for line in doc[0].get_text().splitlines() if line.strip()]
        assert lines[0] == "Mục lục"
        entries = dict(zip(lines[1:25:2], lines[2:25:2], strict=True))
        assert len(entries) == 12
        for title, page in entries.items():
            assert title in " ".join(doc[int(page) - 1].get_text().split()), (title, page)
        assert int(entries["6 Chương 6"]) >= 4
        links = sorted((n["from"].y0, n["page"] + 1) for n in doc[0].get_links() if n["kind"] == 1)
    assert [page for _, page in links] == [int(page) for page in entries.values()]


def test_html_page_stands_alone_and_has_no_scripts(tmp_path: Path) -> None:
    text = MARKDOWN + "\n<script>alert(1)</script>\n\n<img src=x onerror=alert(2)>\n"
    (out,), report = run("markup.convert", [_md(tmp_path, text)], {"target": "html"}, tmp_path)
    page = out.read_text(encoding="utf-8")
    assert "<title>Báo cáo quý</title>" in page and PICTURE in page and "<math" in page
    assert "alert(" not in page and "onerror" not in page
    assert "1 pictures are not inside the file" in report.warnings[0]


def test_word_to_markdown_with_pictures(tmp_path: Path) -> None:
    document = docx.Document()
    document.add_heading("Tiêu đề", 1)
    document.add_paragraph("Đoạn văn tiếng Việt.")
    document.add_picture(io.BytesIO(_png("#ff0000")))
    table = document.add_table(2, 2)
    for i, text in enumerate(("cột một", "cột hai", "ô ba", "ô bốn")):
        table.cell(i // 2, i % 2).text = text
    src = tmp_path / "tài liệu (1).docx"
    document.save(str(src))
    (md, picture), report = run("markup.convert", [src], {"target": "md"}, tmp_path / "m")
    text = md.read_text(encoding="utf-8")
    assert report.ok, report
    assert "# Tiêu đề" in text and picture.read_bytes() == _png("#ff0000")
    assert picture.name in text and " " not in picture.name and "(" not in picture.name
    (page,), report = run("markup.convert", [src], {"target": "html"}, tmp_path / "h")
    assert report.ok and base64.b64encode(_png("#ff0000")).decode() in page.read_text("utf-8")
    with pytest.raises(ValidationFailed, match="Office"):
        run("markup.convert", [src], {"target": "pdf"}, tmp_path / "p")


def test_notebook(tmp_path: Path) -> None:
    cells = [
        {"cell_type": "markdown", "metadata": {}, "source": ["# Phân tích\n", "Kết quả đo"]},
        {"cell_type": "code", "metadata": {}, "execution_count": 1, "source": ["ve_bieu_do()"],
         "outputs": [{"output_type": "display_data", "metadata": {},
                      "data": {"image/png": base64.b64encode(_png()).decode()}}]},
    ]  # fmt: skip
    src = tmp_path / "a.ipynb"
    src.write_text(
        json.dumps({"cells": cells, "metadata": {}, "nbformat": 4, "nbformat_minor": 5}), "utf-8"
    )
    (out,), report = run("markup.convert", [src], {"target": "docx"}, tmp_path / "d")
    assert report.ok and report.details["pictures"] == 1, report
    (md, picture), report = run("markup.convert", [src], {"target": "md"}, tmp_path / "m")
    text = md.read_text(encoding="utf-8")
    assert "# Phân tích" in text and "ve_bieu_do()" in text and report.ok
    assert picture.read_bytes() == _png()


LATEX = r"""\documentclass{article}
\usepackage[utf8]{inputenc}
\title{Luận văn}
\newcommand{\ten}{Nguyễn Văn Ấn}
\begin{document}
\maketitle
\section{Mở đầu}
Tác giả \ten{} viết \textbf{đậm}: $\frac{a}{b}$.
\input{/etc/passwd}
\begin{tabular}{lr} Phở & 12 \\ Bún & 7 \end{tabular}
\end{document}
"""


def test_latex(tmp_path: Path) -> None:
    src = _md(tmp_path, LATEX, "a.tex")
    (out,), report = run("markup.convert", [src], {"target": "docx"}, tmp_path)
    text = "\n".join(p.text for p in docx.Document(str(out)).paragraphs)
    assert "Nguyễn Văn Ấn" in text and "root:" not in text
    assert report.details["tables"] == 1 and report.details["formulas"] == 1


def test_a_document_cannot_read_other_files(tmp_path: Path) -> None:
    secret = tmp_path / "secret.png"
    secret.write_bytes(_png("#123456"))
    src = _md(tmp_path, f"![x]({secret.as_posix()}) ![y](file:///{secret.as_posix()}) chữ")
    outs, report = run("markup.convert", [src], {"target": "docx"}, tmp_path)
    with zipfile.ZipFile(outs[0]) as zf:
        assert not [n for n in zf.namelist() if n.startswith("word/media/")]
    assert "2 pictures" in report.warnings[0]


def test_every_reader_is_named_right(tmp_path: Path) -> None:
    """Whatever we write, we can read again as the same document."""
    tree, _ = load(_md(tmp_path), tmp_path / "w")
    words = set(re.findall(r"\w+", text_of(tree)))
    for target in ("rst", "org", "tex", "typ", "adoc", "wiki", "html", "ipynb"):
        (out, *_), _ = run(
            "markup.convert", [tmp_path / "báo cáo.md"], {"target": target}, tmp_path / target
        )
        if target == "wiki":  # the anchors that Pandoc puts before headings are no lost content
            _, report = run("markup.convert", [out], {"target": "md"}, tmp_path / "anchors")
            assert not any("raw" in w for w in report.warnings), report
        again, _ = load(out, tmp_path / f"{target}-again")
        assert len(words - set(re.findall(r"\w+", text_of(again)))) <= 1, target
        assert shape(again)["headings"] >= 2, target  # some read the title as a heading


def test_typst_with_styles_and_with_unreadable_parts(tmp_path: Path) -> None:
    text = """#show raw: set text(font: "X") if true
= Chương một
Chữ `mã lệnh` và $E = m c^2$, xem #link("https://example.com")[liên kết]. // `ghi chú`
"""
    (out,), report = run(
        "markup.convert", [_md(tmp_path, text, "a.typ")], {"target": "md"}, tmp_path / "a"
    )
    made = out.read_text(encoding="utf-8")
    assert report.ok and "`mã lệnh`" in made and "](https://example.com)" in made, report
    hidden = "#let khung(x) = if false [#x]\n" + text.replace("`mã lệnh`", "#khung[`mã lệnh`]")
    _, report = run(
        "markup.convert", [_md(tmp_path, hidden, "b.typ")], {"target": "md"}, tmp_path / "b"
    )
    assert "Only 0 of 1 pieces of code could be read." in report.warnings, report


def test_old_encoding(tmp_path: Path) -> None:
    path = tmp_path / "cũ.html"
    path.write_bytes("<p>Ho\u0300a bi\u0300nh</p>".encode("cp1258"))
    assert read_text(path)[1] == "cp1258"
    (out,), _ = run("markup.convert", [path], {"target": "txt"}, tmp_path)
    assert out.read_text(encoding="utf-8").strip() == "Hòa bình"
