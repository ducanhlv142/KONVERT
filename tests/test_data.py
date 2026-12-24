"""Structured data. Every conversion is checked by reading the result with another library."""

from __future__ import annotations

import csv
import io
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

import openpyxl
import pytest
import yaml
from lxml import etree

from core.detect import detect
from core.errors import ValidationFailed
from plugins.data import tables
from tests.test_pdf_ops import run

PEOPLE = [
    {"tên": "Nguyễn Văn Ấn", "mã": "007", "điện thoại": "0901234567", "tuổi": 31, "điểm": 8.25},
    {"tên": "Lê \"Bé\" Thị, Ba", "mã": "012", "điện thoại": "+84 90", "tuổi": 25, "điểm": 9.5},
    {"tên": "Dòng 1\nDòng 2 | a<b", "mã": "100", "điện thoại": "", "tuổi": 40, "điểm": 10.0},
]  # fmt: skip


def _csv(path: Path, delimiter: str = ",", encoding: str = "utf-8") -> Path:
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=delimiter)
    writer.writerow(PEOPLE[0])
    writer.writerows(p.values() for p in PEOPLE)
    path.write_bytes(buf.getvalue().encode(encoding))
    return path


def _sheet(path: Path, title: str | None = None) -> list[list[Any]]:
    book = openpyxl.load_workbook(path)
    return [list(r) for r in (book[title] if title else book.active).iter_rows(values_only=True)]


@pytest.mark.parametrize(
    ("delimiter", "encoding"),
    [(",", "utf-8"), (";", "utf-8-sig"), ("\t", "utf-16"), ("|", "utf-8")],
)
def test_csv_to_excel_keeps_codes_and_makes_numbers(
    tmp_path: Path, delimiter: str, encoding: str
) -> None:
    src = _csv(tmp_path / "người.csv", delimiter, encoding)
    (out,), report = run("data.convert", [src], {}, tmp_path)
    assert report.ok and report.details["rows"] == 3, report
    assert out.name == "người.xlsx"
    header, *rows = _sheet(out)
    assert header == list(PEOPLE[0])
    assert rows[0] == ["Nguyễn Văn Ấn", "007", "0901234567", 31, 8.25]
    assert rows[2][0] == "Dòng 1\nDòng 2 | a<b" and rows[2][4] == 10


def test_every_format_gives_the_same_data(tmp_path: Path) -> None:
    src = tmp_path / "a.json"
    src.write_text(json.dumps(PEOPLE, ensure_ascii=False), encoding="utf-8")
    want = [{k: tables.as_text(v) for k, v in p.items()} for p in PEOPLE]
    for target in ("xlsx", "csv", "tsv", "jsonl", "yaml", "xml"):
        (out,), report = run("data.convert", [src], {"target": target}, tmp_path / target)
        assert not detect(out, out.name).extension_mismatch
        expected_note = ["Names that XML"] if target == "xml" else []
        assert [w[:14] for w in report.warnings] == expected_note, (target, report)
        (back,), _ = run("data.convert", [out], {"target": "json"}, tmp_path / f"{target}-b")
        got = json.loads(back.read_text(encoding="utf-8"))
        if target == "xml":
            got = got["root"]["item"]
            assert [list(g.values())[0] for g in got] == [p["tên"] for p in PEOPLE]
            continue
        seen = [{k: tables.as_text(v).removesuffix(".0") for k, v in g.items()} for g in got]
        assert seen == [{k: v.removesuffix(".0") for k, v in w.items()} for w in want], target


def test_other_libraries_read_the_results(tmp_path: Path) -> None:
    src = tmp_path / "a.json"
    src.write_text(json.dumps(PEOPLE), encoding="utf-8")
    (out,), _ = run("data.convert", [src], {"target": "yaml"}, tmp_path / "y")
    assert yaml.safe_load(out.read_text(encoding="utf-8")) == PEOPLE
    assert "Nguyễn Văn Ấn" in out.read_text(encoding="utf-8")
    (out,), _ = run("data.convert", [src], {"target": "csv"}, tmp_path / "c")
    assert out.read_bytes().startswith(b"\xef\xbb\xbf")  # Excel needs it for Vietnamese
    with out.open(encoding="utf-8-sig", newline="") as fh:
        assert [r["tên"] for r in csv.DictReader(fh)] == [p["tên"] for p in PEOPLE]
    (out,), _ = run("data.convert", [src], {"target": "html"}, tmp_path / "h")
    rows = etree.HTML(out.read_text(encoding="utf-8")).xpath("//tbody/tr")
    assert len(rows) == 3 and rows[2].xpath("string(td[1])") == "Dòng 1Dòng 2 | a<b"
    (out,), _ = run("data.convert", [src], {"target": "md"}, tmp_path / "m")
    lines = out.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 5 and lines[4].startswith("| Dòng 1<br>Dòng 2 \\| a&lt;b |")


XML = """<?xml version="1.0" encoding="UTF-8"?>
<!-- ghi chú -->
<đơn_hàng xmlns:x="urn:x" số="12">
  <khách x:loại="vip">Trần Thị Bưởi</khách>
  <món mã="01"><tên>Phở</tên><giá>45000</giá></món>
  <món mã="02"><tên>Chè &amp; kem</tên><giá>20000</giá></món>
  <ghi_chú/>
</đơn_hàng>"""


def test_xml_there_and_back(tmp_path: Path) -> None:
    src = tmp_path / "a.xml"
    src.write_text(XML, encoding="utf-8")
    (out,), report = run("data.convert", [src], {"target": "json"}, tmp_path / "j")
    order = json.loads(out.read_text(encoding="utf-8"))["đơn_hàng"]
    assert report.ok, report
    assert order["@số"] == "12" and order["ghi_chú"] is None
    assert order["khách"] == {"@x:loại": "vip", "#text": "Trần Thị Bưởi"}
    assert order["món"][1] == {"@mã": "02", "tên": "Chè & kem", "giá": "20000"}
    (back,), report = run("data.convert", [out], {"target": "xml"}, tmp_path / "x")
    assert report.ok, report

    def shape(path: Path) -> list[Any]:
        root = etree.fromstring(path.read_bytes(), etree.XMLParser(remove_comments=True))
        return [(e.tag, dict(e.attrib), (e.text or "").strip()) for e in root.iter()]

    assert shape(back) == shape(src)
    (table,), report = run("data.convert", [src], {"target": "xlsx"}, tmp_path / "t")
    assert _sheet(table)[1:] == [["01", "Phở", 45000], ["02", "Chè & kem", 20000]]
    assert "Not in the table" in report.warnings[0]


def test_nested_json_and_several_tables(tmp_path: Path) -> None:
    src = tmp_path / "shop.json"
    data = {
        "khách": [{"id": 1, "địa chỉ": {"phố": "Lê Lợi", "số": 5}, "thẻ": ["a", "b"]}],
        "đơn": [{"id": 9, "tổng": 1.5}, {"id": 10, "ghi chú": "gấp"}],
    }
    src.write_text(json.dumps(data), encoding="utf-8")
    (out,), report = run("data.convert", [src], {}, tmp_path / "x")
    assert report.ok, report
    assert openpyxl.load_workbook(out).sheetnames == ["khách", "đơn"]
    assert _sheet(out, "khách") == [
        ["id", "địa chỉ.phố", "địa chỉ.số", "thẻ"], [1, "Lê Lợi", 5, '["a", "b"]'],
    ]  # fmt: skip
    assert _sheet(out, "đơn") == [["id", "tổng", "ghi chú"], [9, 1.5, None], [10, None, "gấp"]]
    outs, report = run("data.convert", [src], {"target": "csv"}, tmp_path / "c")
    assert [o.name for o in outs] == ["shop_1.csv", "shop_2.csv"] and report.ok


def test_excel_dates_sheets_formulas(tmp_path: Path) -> None:
    book = openpyxl.Workbook()
    book.active.title = "Tháng 1"
    book.active.append(["ngày", "lúc", "tiền", "đúng"])
    book.active.append([date(2026, 1, 31), datetime(2026, 1, 31, 8, 30), 1500000, True])
    second = book.create_sheet("Tháng 2")
    second.append(["tổng"])
    second.append(["=1+1"])
    book.create_sheet("trống")
    src = tmp_path / "a.xlsx"
    book.save(src)
    (out,), report = run("data.convert", [src], {"target": "json"}, tmp_path)
    assert json.loads(out.read_text(encoding="utf-8"))["Tháng 1"] == [
        {"ngày": "2026-01-31", "lúc": "2026-01-31T08:30:00", "tiền": 1500000, "đúng": True}
    ]
    assert any("formulas" in w for w in report.warnings)


def test_text_never_becomes_a_formula(tmp_path: Path) -> None:
    src = tmp_path / "a.csv"
    src.write_text("a,b\n=1+1,+84901\n@SUM(1),-x\n", encoding="utf-8")
    (out,), report = run("data.convert", [src], {}, tmp_path)
    cells = [c for row in openpyxl.load_workbook(out).active.iter_rows() for c in row]
    assert all(c.data_type == "s" for c in cells) and cells[2].value == "=1+1" and report.ok


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (["1", "-20", ""], [1, -20, None]),
        (["1.5", "2"], [1.5, 2]),
        (["007", "8"], ["007", "8"]),
        (["1,5", "2"], ["1,5", "2"]),
        (["1.500", "20.000"], ["1.500", "20.000"]),  # thousands in Vietnamese
        (["1234567890123456"], ["1234567890123456"]),  # more digits than Excel keeps
        (["1e5", "3"], ["1e5", "3"]),
        (["-0"], ["-0"]),
    ],
)
def test_only_unmistakable_numbers_are_numbers(values: list[str], expected: list[Any]) -> None:
    rows, _ = tables.recognise_numbers([{"x": v} for v in values])
    assert [r["x"] for r in rows] == expected


def test_toml_and_yaml_sources(tmp_path: Path) -> None:
    toml = tmp_path / "a.toml"
    toml.write_text('tên = "Ấn"\nngày = 2026-01-31\n[máy]\ncổng = [80, 443]\n'.replace(
        "tên", '"tên"').replace("ngày", '"ngày"').replace("máy", '"máy"').replace("cổng", '"cổng"'),
        encoding="utf-8")  # fmt: skip
    (out,), report = run("data.convert", [toml], {"target": "yaml"}, tmp_path / "a")
    assert report.ok and yaml.safe_load(out.read_text(encoding="utf-8")) == {
        "tên": "Ấn", "ngày": "2026-01-31", "máy": {"cổng": [80, 443]},
    }  # fmt: skip
    yml = tmp_path / "b.yml"
    yml.write_text("gốc: &g {a: 1}\nbản: *g\n1: x\n", encoding="utf-8")
    (out,), report = run("data.convert", [yml], {"target": "json"}, tmp_path / "b")
    assert json.loads(out.read_text("utf-8")) == {"gốc": {"a": 1}, "bản": {"a": 1}, "1": "x"}


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("a.json", '{"a": 1,}'),
        ("a.json", '{"a": NaN}'),
        ("deep.json", "[" * 100_000),
        ("a.yaml", "a: [1"),
        ("a.yaml", "!!python/object/apply:os.system ['echo x']"),
        ("bomb.yaml", "a: &a [x,x,x,x,x,x,x,x,x,x]\n" + "".join(
            f"{c}: &{c} [{','.join(['*' + p] * 10)}]\n"
            for p, c in zip("abcdefgh", "bcdefghi", strict=True))),
        ("a.toml", "a = "),
        ("a.xml", "<a><b></a>"),
        ("bomb.xml", '<!DOCTYPE a [<!ENTITY x "y"><!ENTITY z "&x;&x;">]><a>&z;</a>'),
        ("file.xml", '<!DOCTYPE a [<!ENTITY x SYSTEM "file:///etc/passwd">]><a>&x;</a>'),
        ("a.jsonl", '{"a": 1}\nxx'),
    ],
)  # fmt: skip
def test_bad_and_hostile_files_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, text: str
) -> None:
    monkeypatch.setattr(tables, "MAX_VALUES", 200_000)  # the real limit takes seconds to reach
    src = tmp_path / name
    src.write_text(text, encoding="utf-8")
    with pytest.raises(ValidationFailed):
        run("data.convert", [src], {"target": "json" if name != "a.json" else "yaml"}, tmp_path)


def test_header_can_be_switched_off(tmp_path: Path) -> None:
    src = tmp_path / "a.csv"
    src.write_text("1,x\n2,y\n", encoding="utf-8")
    (out,), report = run("data.convert", [src], {"target": "json", "header": False}, tmp_path)
    assert json.loads(out.read_text("utf-8")) == [
        {"column 1": 1, "column 2": "x"}, {"column 1": 2, "column 2": "y"},
    ]  # fmt: skip
    assert report.ok
