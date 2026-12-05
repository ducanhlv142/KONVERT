"""Parse human page selections such as "1-3,5,8-" (1-based, order preserved)."""

from __future__ import annotations

import re

from core.errors import ValidationFailed

_TOKEN = re.compile(r"(\d*)(-?)(\d*)")


def _parse_token(token: str, total: int) -> list[int]:
    m = _TOKEN.fullmatch(token)
    if not m or not (m.group(1) or m.group(3)):
        raise ValidationFailed(f"Invalid page selection: “{token}”.")
    first, dash, last = m.groups()
    if not dash:
        start = end = int(first)
    else:
        start = int(first) if first else 1
        end = int(last) if last else total
    for page in (start, end):
        if not 1 <= page <= total:
            raise ValidationFailed(f"Page {page} is out of range (1–{total}).")
    step = 1 if end >= start else -1
    return [p - 1 for p in range(start, end + step, step)]


def parse_pages(spec: str, total: int) -> list[int]:
    """Zero-based page indexes in the order given. Empty or "all" selects every page."""
    spec = spec.strip().lower().replace(" ", "")
    if spec in ("", "all", "*"):
        return list(range(total))
    out: list[int] = []
    for token in filter(None, spec.split(",")):
        out.extend(_parse_token(token, total))
    if not out:
        raise ValidationFailed("No pages selected.")
    return out


def parse_groups(spec: str, total: int) -> list[list[int]]:
    """One group of pages per comma-separated token (used for split-by-ranges)."""
    groups = [_parse_token(t, total) for t in spec.strip().replace(" ", "").split(",") if t]
    if not groups:
        raise ValidationFailed("No page ranges given.")
    return groups
