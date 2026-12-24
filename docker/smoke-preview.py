"""Run inside the API container: previews must work there while locked in (core/adapters/preview.py)."""

import tempfile
from pathlib import Path

import pymupdf

from core.adapters import preview
from core.config import get_settings

assert get_settings().job_isolation == "required"
with tempfile.TemporaryDirectory() as tmp:
    source = Path(tmp) / "a.pdf"
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "KONVERT")
    document.save(source)
    png = preview.render("pdf", source, 200)
assert png[:4] == b"\x89PNG", "no picture"
print(f"ok preview ({len(png)} bytes)")
