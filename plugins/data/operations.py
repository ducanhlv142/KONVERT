"""Convert structured data between CSV, TSV, JSON, JSON Lines, YAML, XML, TOML and Excel."""

from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, Field

from core.detect import detect
from core.errors import ValidationFailed
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation
from plugins.data import formats, tables

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
INPUTS = [
    "text/csv", "text/tab-separated-values", "application/json", "application/x-ndjson",
    "application/yaml", "application/xml", "application/toml", XLSX,
]  # fmt: skip
TABULAR = {"csv", "tsv", "xlsx", "md", "html"}  # targets that hold tables only


class ConvertParams(BaseModel):
    target: Literal["xlsx", "csv", "tsv", "json", "jsonl", "yaml", "xml", "md", "html"] = Field(
        "xlsx", title="Convert to", description="md and html = a table for documents and web pages."
    )
    header: bool = Field(
        True,
        title="The first row holds the column names",
        json_schema_extra={"only_for": ["csv", "tsv", "xlsx", "xls", "txt"]},
    )
    numbers: bool = Field(
        True,
        title="Recognise numbers in text files",
        description="Codes such as 007 and phone numbers always stay as they are.",
        json_schema_extra={"only_for": ["csv", "tsv", "txt"]},
    )


def _load(path: Path, p: ConvertParams) -> tuple[Any, str, list[str]]:
    ext = detect(path, path.name).extension
    reader = formats.READERS.get(ext)
    if reader is None:
        raise ValidationFailed(f"“{path.name}” is not a supported data file.")
    tree = reader(path, p.header)
    warnings: list[str] = []
    if ext in ("csv", "tsv") and p.numbers:
        tree, warnings = tables.recognise_numbers(tree)
    return tree, ext, warnings


def _tables(
    tree: Any, ext: str, p: ConvertParams, fallback: str
) -> tuple[dict[str, list[tables.Row]], list[str]]:
    found, warnings = tables.to_tables(tree)
    if ext == "xml" and p.numbers:  # everything in XML is text
        for name in found:
            found[name], more = tables.recognise_numbers(found[name])
            warnings += more
    return {name or fallback: rows for name, rows in found.items()}, warnings


@register_operation
class Convert(BaseOperation):
    id: ClassVar[str] = "data.convert"
    title: ClassVar[str] = "Convert data (Excel, CSV, JSON, YAML, XML…)"
    title_vi: ClassVar[str] = "Chuyển dữ liệu (Excel, CSV, JSON, YAML, XML…)"
    group: ClassVar[str] = "data"
    input_types: ClassVar[list[str]] = INPUTS
    output_types: ClassVar[list[str]] = [*INPUTS, "text/markdown", "text/html"]
    params_schema: ClassVar[type[BaseModel]] = ConvertParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = ConvertParams.model_validate(params)
        tree, ext, _ = _load(inputs[0], p)
        stem = inputs[0].stem or "data"
        ctx.progress(0.5, "Writing")
        if p.target not in TABULAR:
            out = ctx.output_dir / f"{stem}.{p.target}"
            formats.TREE_WRITERS[p.target](tree, out)
            return [out]
        found, _ = _tables(tree, ext, p, "Sheet1")
        if p.target == "xlsx":
            out = ctx.output_dir / f"{stem}.xlsx"
            formats.write_xlsx(found, out)
            return [out]
        outputs = []
        for number, rows in enumerate(found.values(), 1):
            name = f"{stem}_{number}" if len(found) > 1 else stem
            out = ctx.output_dir / f"{name}.{p.target}"
            if p.target in ("csv", "tsv"):
                formats.write_csv(rows, out, "," if p.target == "csv" else "\t")
            else:
                {"md": formats.write_markdown, "html": formats.write_html}[p.target](rows, out)
            outputs.append(out)
        return outputs

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        """Read the result again and compare every value with the original."""
        p = ConvertParams.model_validate(params)
        tree, ext, warnings = _load(inputs[0], p)
        report = FidelityReport(warnings=warnings)
        if ext == "xml" and formats.mixed_xml(inputs[0]):
            report.warnings.append("Text between elements was joined; its position is lost.")
        if ext == "xlsx" and _formulas_without_result(inputs[0]):
            report.warnings.append(
                "Some formulas have no saved result and came out empty. "
                "Open and save the file in Excel or LibreOffice first."
            )
        if p.target in TABULAR:
            found, more = _tables(tree, ext, p, "Sheet1")
            report.warnings += more
            report.details["rows"] = sum(len(rows) for rows in found.values())
            report.details["tables"] = len(found)
            if p.target in ("md", "html"):
                report.ok = not report.warnings
                return report
            same = all(
                _cells(rows, p.target) == _cells(again, p.target)
                for rows, again in zip(
                    found.values(), _read_tables(outputs, len(found)), strict=True
                )
            )
        else:
            again = formats.READERS[p.target](outputs[0], True)
            if p.target == "jsonl" and not isinstance(tree, list):
                again = again[0]
            same = _comparable(tree) == _comparable(again) if p.target == "xml" else tree == again
            if p.target == "xml" and ext != "xml":
                renamed = sorted(n for n in _keys(tree) if formats.xml_name(n) != n)
                if renamed:
                    report.warnings.append(
                        f"Names that XML does not allow were changed: {', '.join(renamed[:5])}."
                    )
        if not same:
            report.warnings.append("Some values differ from the original.")
        report.ok = not report.warnings
        return report


def _read_tables(outputs: list[Path], count: int) -> list[list[tables.Row]]:
    if outputs[0].suffix != ".xlsx":
        return [formats.READERS[o.suffix[1:]](o, True) for o in outputs]
    tree = formats.read_xlsx(outputs[0], True)
    return [tree] if count == 1 else list(tree.values())


def _cells(rows: list[tables.Row], target: str) -> list[list[str]]:
    names = tables.columns(rows)
    grid = [[_text(row.get(n), target) for n in names] for row in rows]
    while grid and not any(grid[-1]):
        grid.pop()  # empty rows at the end cannot be told from no rows
    return [tables.unique_names(names), *grid]


def _text(value: Any, target: str) -> str:
    if target == "xlsx" and isinstance(value, float) and value.is_integer():
        value = int(value)  # Excel does not distinguish 2.0 from 2
    return tables.as_text(value).replace("\r\n", "\n")


def _comparable(tree: Any) -> list[str]:
    """All values in order, as text: XML has no numbers, and `[1]` and `1` look the same."""
    if isinstance(tree, dict):
        return [t for v in tree.values() for t in _comparable(v)]
    if isinstance(tree, list):
        return [t for v in tree for t in _comparable(v)]
    text = tables.as_text(tree).strip()
    return [text] if text else []


def _keys(tree: Any) -> set[str]:
    if isinstance(tree, dict):
        return {k.lstrip("@#") for k in tree} | {n for v in tree.values() for n in _keys(v)}
    return {n for v in tree for n in _keys(v)} if isinstance(tree, list) else set()


def _formulas_without_result(path: Path) -> bool:
    import openpyxl

    formulas = openpyxl.load_workbook(path, read_only=True)
    results = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        for a, b in zip(formulas.worksheets, results.worksheets, strict=True):
            for row_a, row_b in zip(a.iter_rows(), b.iter_rows(), strict=False):
                for x, y in zip(row_a, row_b, strict=False):
                    if x.data_type == "f" and y.value is None:
                        return True
    finally:
        formulas.close()
        results.close()
    return False
