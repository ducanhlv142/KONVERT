"""Turning nested data into tables and back, and guessing numbers without damaging codes."""

from __future__ import annotations

import base64
import json
import re
from collections import Counter
from datetime import date, datetime, time
from typing import Any

from core.errors import ValidationFailed

Row = dict[str, Any]
MAX_VALUES = 5_000_000  # guards against files that expand (YAML references to references)

_INT = re.compile(r"-?(0|[1-9]\d{0,14})")
_DECIMAL = re.compile(r"-?(0|[1-9]\d{0,13})\.(\d{1,14})")


def simplify(value: Any) -> Any:
    """Only what JSON knows: dicts with text keys, lists, text, numbers, true/false, null."""
    seen = 0

    def one(node: Any) -> Any:
        nonlocal seen
        seen += 1
        if seen > MAX_VALUES:
            raise ValidationFailed("This file contains too much data.")
        if isinstance(node, dict):
            return {k if isinstance(k, str) else _key(k): one(v) for k, v in node.items()}
        if isinstance(node, list | tuple | set):
            return [one(v) for v in node]
        if isinstance(node, datetime) and node.time() == time() and node.tzinfo is None:
            return node.date().isoformat()  # Excel has no dates without a time
        if isinstance(node, date | time):
            return node.isoformat()
        if isinstance(node, bytes):
            return base64.b64encode(node).decode("ascii")
        if isinstance(node, float) and (node != node or node in (float("inf"), float("-inf"))):
            return None
        return node

    try:
        return one(value)
    except RecursionError as exc:
        raise ValidationFailed("The data is nested too deeply.") from exc


def _key(key: Any) -> str:
    return json.dumps(key) if isinstance(key, bool) or key is None else str(key)


def unique_names(names: list[Any]) -> list[str]:
    """Column names: never empty, never twice."""
    out: list[str] = []
    for i, raw in enumerate(names, 1):
        base = str(raw).strip() if raw not in (None, "") else ""
        base = base or f"column {i}"
        name, n = base, 2
        while name in out:
            name, n = f"{base} ({n})", n + 1
        out.append(name)
    return out


def from_grid(grid: list[list[Any]], header: bool) -> list[Row]:
    if not grid:
        return []
    width = max(len(r) for r in grid)
    first = list(grid[0]) + [None] * (width - len(grid[0])) if header else [None] * width
    names = unique_names(first)
    return [dict(zip(names, [*r, *[None] * (width - len(r))], strict=True)) for r in grid[header:]]


def columns(rows: list[Row]) -> list[str]:
    """All column names, in the order in which they first appear."""
    return list(dict.fromkeys(name for row in rows for name in row))


def _is_rows(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(v, dict) for v in value)


def to_tables(tree: Any) -> tuple[dict[str, list[Row]], list[str]]:
    """({table name: rows}, warnings). Lists of records become tables; the rest is flattened."""
    warnings: list[str] = []
    name = ""
    while isinstance(tree, dict) and len(tree) == 1:
        key, inner = next(iter(tree.items()))
        if not isinstance(inner, dict | list):
            break
        name, tree = key, inner
    if isinstance(tree, dict):
        parts = {k: v for k, v in tree.items() if _is_rows(v)}
        if parts:
            rest = [k for k in tree if k not in parts]
            if rest:
                warnings.append(f"Not in the table: {', '.join(rest[:8])}.")
            return {k: _flat_rows(v) for k, v in parts.items()}, warnings
        return {name: _flat_rows([tree])}, warnings
    if isinstance(tree, list):
        if tree and all(isinstance(v, list) for v in tree):
            return {name: from_grid(tree, header=False)}, warnings
        return {name: _flat_rows([v if isinstance(v, dict) else {"value": v} for v in tree])}, []
    return {name: [{"value": tree}]}, warnings


def _flat_rows(rows: list[Any]) -> list[Row]:
    return [_flat(r) for r in rows]


def _flat(record: dict[str, Any], prefix: str = "") -> Row:
    """{"a": {"b": 1}} → {"a.b": 1}; lists stay together as JSON text."""
    out: Row = {}
    for key, value in record.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict) and value:
            out |= _flat(value, f"{name}.")
        elif isinstance(value, dict | list):
            out[name] = json.dumps(value, ensure_ascii=False)
        else:
            out[name] = value
    return out


def recognise_numbers(rows: list[Row]) -> tuple[list[Row], list[str]]:
    """Text columns that hold nothing but plain numbers become numbers.

    A column stays text if one value is not a plain number (007, +84…, 1e5, 1,5), or if it could
    just as well be written the Vietnamese way (1.500 = one thousand five hundred).
    """
    warnings: list[str] = []
    convert: dict[str, bool] = {}
    for name in columns(rows):
        values = [r[name] for r in rows if r.get(name) not in (None, "")]
        if not values or not all(isinstance(v, str) for v in values):
            continue
        decimals = [m[2] for v in values if (m := _DECIMAL.fullmatch(v))]
        plain = all(_INT.fullmatch(v) or _DECIMAL.fullmatch(v) for v in values)
        if plain and decimals and all(len(d) == 3 for d in decimals):
            warnings.append(
                f"Column “{name}” was kept as text: 1.500 can mean 1500 or one and a half."
            )
        elif plain and "-0" not in values:
            convert[name] = bool(decimals)
    if not convert:
        return rows, warnings
    return [
        {k: _number(v, convert[k]) if k in convert else v for k, v in row.items()} for row in rows
    ], warnings


def _number(value: Any, decimal: bool) -> Any:
    if value in (None, ""):
        return None
    return float(value) if decimal and "." in value else int(value)


def as_text(value: Any) -> str:
    """How a value is written into CSV, Markdown, HTML and XML."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def most_common_width(rows: list[list[str]]) -> tuple[int, int]:
    """(number of columns, number of rows that have it)."""
    return Counter(len(r) for r in rows).most_common(1)[0] if rows else (0, 0)
