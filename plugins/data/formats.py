"""Readers and writers. Readers return plain data (`tables.simplify`); CSV and Excel give rows."""

from __future__ import annotations

import csv
import html
import io
import json
import re
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape, quoteattr

import openpyxl
import yaml
from lxml import etree
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from core.errors import OperationFailed, ValidationFailed
from core.textfiles import read_text
from plugins.data.tables import (
    Row,
    as_text,
    columns,
    from_grid,
    most_common_width,
    simplify,
    unique_names,
)

EXCEL_ROWS, EXCEL_COLUMNS, EXCEL_TEXT = 1_048_576, 16_384, 32_767
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_XML_NAME = re.compile(r"[^\W\d][\w.-]*(:[^\W\d][\w.-]*)?")
csv.field_size_limit(100_000_000)


# --- reading ---------------------------------------------------------------------------------------
def read_json(path: Path, _header: bool) -> Any:
    def refuse(name: str) -> None:
        raise ValidationFailed(f"“{name}” is not allowed in JSON.")

    try:
        return simplify(json.loads(_text(path), parse_constant=refuse))
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ValidationFailed(f"This is not valid JSON ({_where(exc)}).") from exc


def read_jsonl(path: Path, _header: bool) -> Any:
    out = []
    for number, line in enumerate(_text(path).split("\n"), 1):
        if line.strip():
            try:
                out.append(json.loads(line))
            except (json.JSONDecodeError, RecursionError) as exc:
                raise ValidationFailed(f"Line {number} is not valid JSON.") from exc
    return simplify(out)


def read_yaml(path: Path, _header: bool) -> Any:
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    try:
        documents = list(yaml.load_all(_text(path), Loader=loader))  # noqa: S506 - a safe loader
    except (yaml.YAMLError, RecursionError, ValueError) as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f"line {mark.line + 1}" if mark else "damaged"
        raise ValidationFailed(f"This is not valid YAML ({where}).") from exc
    return simplify(documents[0] if len(documents) == 1 else documents)


def read_toml(path: Path, _header: bool) -> Any:
    try:
        return simplify(tomllib.loads(_text(path)))
    except (tomllib.TOMLDecodeError, RecursionError) as exc:
        raise ValidationFailed(f"This is not valid TOML ({_where(exc)}).") from exc


def read_xml(path: Path, _header: bool) -> Any:
    """Attributes become "@name", text next to them "#text", repeated elements a list."""
    # Nothing outside the file is ever loaded, and entities are not expanded.
    parser = etree.XMLParser(
        resolve_entities=False, no_network=True, load_dtd=False, remove_comments=True,
        remove_pis=True, huge_tree=False,
    )  # fmt: skip
    if path.stat().st_size > 100_000_000:
        raise OperationFailed("This file is too large (limit 100 MB).")
    try:
        root = etree.fromstring(path.read_bytes(), parser)
    except etree.XMLSyntaxError as exc:
        raise ValidationFailed(f"This is not valid XML (line {exc.lineno}).") from exc
    if any(node.tag is etree.Entity for node in root.iter()):
        raise ValidationFailed("XML files that define their own entities are not supported.")
    try:
        return simplify({_name(root): _element(root, {})})
    except RecursionError as exc:
        raise ValidationFailed("The data is nested too deeply.") from exc


def _name(element: Any) -> str:
    local = etree.QName(element).localname
    return f"{element.prefix}:{local}" if element.prefix else str(local)


def _element(element: Any, known: dict[str | None, str]) -> Any:
    out: dict[str, Any] = {}
    for prefix, uri in element.nsmap.items():
        if known.get(prefix) != uri:
            out[f"@xmlns:{prefix}" if prefix else "@xmlns"] = uri
    names = {uri: prefix for prefix, uri in element.nsmap.items() if prefix}
    names["http://www.w3.org/XML/1998/namespace"] = "xml"
    for key, value in element.attrib.items():
        q = etree.QName(key)
        out[f"@{names[q.namespace]}:{q.localname}" if q.namespace else f"@{key}"] = value
    text = (element.text or "") + "".join(child.tail or "" for child in element)
    children: dict[str, Any] = {}
    for child in element:
        value = _element(child, element.nsmap)
        name = _name(child)
        if name in children:
            if not isinstance(children[name], _Many):
                children[name] = _Many([children[name]])
            children[name].append(value)
        else:
            children[name] = value
    if not out and not children:
        return text or None
    if text.strip():
        out["#text"] = text.strip() if children else text
    return out | {k: list(v) if isinstance(v, _Many) else v for k, v in children.items()}


class _Many(list[Any]):
    """Repeated elements, as opposed to a list that is one element's value."""


def mixed_xml(path: Path) -> bool:
    """True if text stands between elements, as in documents: its place cannot be kept."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    root = etree.fromstring(path.read_bytes(), parser)
    return any((child.tail or "").strip() for node in root.iter() for child in node)


def _reader(delimiter: str | None) -> Callable[[Path, bool], Any]:
    def read(path: Path, header: bool) -> Any:
        text = _text(path)
        mark = delimiter or guess_delimiter(text)
        try:
            grid: list[list[Any]] = [
                row for row in csv.reader(io.StringIO(text), delimiter=mark) if row
            ]
        except csv.Error as exc:
            raise ValidationFailed("This table is damaged.") from exc
        return from_grid(grid, header)

    return read


def guess_delimiter(text: str) -> str:
    """The separator that splits most of the first rows into the same number of columns."""
    best, score = ",", (0, 0)
    for mark in (",", ";", "\t", "|"):
        rows = []
        for row in csv.reader(io.StringIO(text[:200_000]), delimiter=mark):
            rows.append(row)
            if len(rows) == 50:
                break
        width, count = most_common_width(rows)
        if width > 1 and (count, width) > score:
            best, score = mark, (count, width)
    return best


def read_xlsx(path: Path, header: bool) -> Any:
    """{sheet: rows}, or only the rows when there is one sheet with content."""
    try:
        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises many kinds for damaged files
        raise ValidationFailed("This Excel file cannot be read.") from exc
    try:
        sheets: dict[str, Any] = {}
        total = 0
        for sheet in book.worksheets:
            sheet.reset_dimensions()  # a wrong size stated in the file would cut rows off
            grid = []
            for row in sheet.iter_rows(values_only=True):
                cells = list(row)
                while cells and cells[-1] is None:
                    cells.pop()
                total += len(cells) + 1
                if total > 5_000_000:
                    raise ValidationFailed("This file contains too much data.")
                grid.append(cells)
            while grid and not grid[-1]:
                grid.pop()
            if grid:
                sheets[sheet.title] = simplify(from_grid(grid, header))
    finally:
        book.close()
    return next(iter(sheets.values())) if len(sheets) == 1 else sheets


READERS: dict[str, Callable[[Path, bool], Any]] = {
    "json": read_json, "jsonl": read_jsonl, "ndjson": read_jsonl, "yaml": read_yaml,
    "yml": read_yaml, "toml": read_toml, "xml": read_xml, "csv": _reader(None),
    "tsv": _reader("\t"), "xlsx": read_xlsx,
}  # fmt: skip


def _text(path: Path) -> str:
    return read_text(path)[0]


def _where(exc: Exception) -> str:
    line = getattr(exc, "lineno", None)
    return f"line {line}" if line else str(exc)[:80] or "damaged"


# --- writing trees ----------------------------------------------------------------------------------
def write_json(tree: Any, out: Path) -> None:
    out.write_text(json.dumps(tree, ensure_ascii=False, indent=2) + "\n", "utf-8", newline="\n")


def write_jsonl(tree: Any, out: Path) -> None:
    lines = tree if isinstance(tree, list) else [tree]
    body = "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines)
    out.write_text(body, "utf-8", newline="\n")


def write_yaml(tree: Any, out: Path) -> None:
    with out.open("w", encoding="utf-8", newline="\n") as fh:
        yaml.dump(tree, fh, Dumper=_YamlDumper, allow_unicode=True, sort_keys=False, width=1000)


class _YamlDumper(yaml.SafeDumper):  # type: ignore[misc]
    def ignore_aliases(self, data: Any) -> bool:
        return True


def write_xml(tree: Any, out: Path) -> None:
    if (
        isinstance(tree, dict)
        and len(tree) == 1
        and not isinstance(next(iter(tree.values())), list)
    ):
        name, value = next(iter(tree.items()))
    else:
        name, value = "root", tree
    parts = ['<?xml version="1.0" encoding="UTF-8"?>\n']
    _write_element(xml_name(name), value, parts, 0)
    out.write_text("".join(parts), "utf-8", newline="\n")


def xml_name(name: str) -> str:
    """`name`, or the closest name XML allows."""
    if _XML_NAME.fullmatch(name):
        return name
    cleaned = re.sub(r"[^\w.-]", "_", name)
    return cleaned if re.match(r"[^\W\d]", cleaned) else f"_{cleaned}"


def _write_element(name: str, value: Any, parts: list[str], depth: int) -> None:
    pad = "  " * depth
    if isinstance(value, list):
        value = {"item": value}
    if not isinstance(value, dict):
        text = escape(_CONTROL.sub("", as_text(value)))
        parts.append(f"{pad}<{name}>{text}</{name}>\n" if text else f"{pad}<{name}/>\n")
        return
    attributes = "".join(
        f" {xml_name(k[1:])}={quoteattr(_CONTROL.sub('', as_text(v)))}"
        for k, v in value.items()
        if k.startswith("@") and not isinstance(v, dict | list)
    )
    text = escape(_CONTROL.sub("", as_text(value.get("#text"))))
    children = [
        (k, v)
        for k, v in value.items()
        if k != "#text" and (not k.startswith("@") or isinstance(v, dict | list))
    ]
    if not children:
        end = f">{text}</{name}>" if text else "/>"
        parts.append(f"{pad}<{name}{attributes}{end}\n")
        return
    parts.append(f"{pad}<{name}{attributes}>{text}\n")
    for key, child in children:
        for one in child if isinstance(child, list) else [child]:
            _write_element(xml_name(key), one, parts, depth + 1)
    parts.append(f"{pad}</{name}>\n")


TREE_WRITERS: dict[str, Callable[[Any, Path], None]] = {
    "json": write_json, "jsonl": write_jsonl, "yaml": write_yaml, "xml": write_xml,
}  # fmt: skip


# --- writing tables ---------------------------------------------------------------------------------
def write_csv(rows: list[Row], out: Path, delimiter: str = ",") -> None:
    names = columns(rows)
    # The byte order mark makes Excel read the file as UTF-8, so Vietnamese is not garbled.
    with out.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh, delimiter=delimiter)
        writer.writerow(names)
        writer.writerows([as_text(row.get(n)) for n in names] for row in rows)


def write_markdown(rows: list[Row], out: Path) -> None:
    def cell(value: Any) -> str:
        text = as_text(value).replace("\\", "\\\\").replace("|", "\\|")
        return html.escape(text, quote=False).replace("\r\n", "\n").replace("\n", "<br>")

    names = columns(rows)
    numeric = {n for n in names if all(isinstance(r.get(n), int | float | None) for r in rows)}
    lines = [
        [cell(n) for n in names],
        ["---:" if n in numeric else "---" for n in names],
        *([cell(r.get(n)) for n in names] for r in rows),
    ]
    out.write_text("".join(f"| {' | '.join(x)} |\n" for x in lines), "utf-8", newline="\n")


def write_html(rows: list[Row], out: Path) -> None:
    def cell(value: Any) -> str:
        return html.escape(as_text(value)).replace("\n", "<br>")

    names = columns(rows)
    head = "".join(f"<th>{cell(n)}</th>" for n in names)
    body = "\n".join(
        f"<tr>{''.join(f'<td>{cell(r.get(n))}</td>' for n in names)}</tr>" for r in rows
    )
    out.write_text(
        f'<!DOCTYPE html>\n<html><head><meta charset="utf-8"><title>{html.escape(out.stem)}</title>\n'
        "<style>body{font-family:system-ui,sans-serif}table{border-collapse:collapse}"
        "th,td{border:1px solid #ccc;padding:4px 8px;text-align:left}th{background:#f3f3f3}</style>"
        f"</head>\n<body><table>\n<thead><tr>{head}</tr></thead>\n<tbody>\n{body}\n</tbody>\n"
        "</table></body></html>\n",
        "utf-8", newline="\n",
    )  # fmt: skip


def write_xlsx(sheets: dict[str, list[Row]], out: Path) -> None:
    book = openpyxl.Workbook(write_only=True)
    titles = unique_names([re.sub(r"[\[\]:*?/\\]", " ", name)[:25] or "Sheet1" for name in sheets])
    for title, rows in zip(titles, sheets.values(), strict=True):
        names = columns(rows)
        if len(rows) + 1 > EXCEL_ROWS or len(names) > EXCEL_COLUMNS:
            raise ValidationFailed("This table is larger than Excel allows.")
        sheet = book.create_sheet(title)
        sheet.freeze_panes = "A2"
        for i, name in enumerate(names, 1):
            longest = max([len(name), *(len(as_text(r.get(name))) for r in rows[:200])])
            sheet.column_dimensions[get_column_letter(i)].width = min(60, longest + 2)
        sheet.append([_cell(sheet, name, bold=True) for name in names])
        for row in rows:
            sheet.append([_cell(sheet, row.get(name)) for name in names])
    book.save(out)


def _cell(sheet: Any, value: Any, bold: bool = False) -> Any:
    if isinstance(value, int) and not isinstance(value, bool) and abs(value) >= 10**15:
        value = str(value)  # Excel keeps 15 digits
    if isinstance(value, str):
        value = _CONTROL.sub("", value)
        if len(value) > EXCEL_TEXT:
            raise ValidationFailed(f"A text is longer than Excel allows ({EXCEL_TEXT} characters).")
    cell = WriteOnlyCell(sheet, value=value)
    if isinstance(value, str):
        cell.data_type = "s"  # text that starts with "=" must not turn into a formula
    if bold:
        cell.font = Font(bold=True)
    return cell
