"""Builders for test PDFs/images with Vietnamese text (no binary fixtures in git)."""

from __future__ import annotations

import io
import random
import unicodedata
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image

_DEJAVU = "/usr/share/fonts/truetype/dejavu"
_WINDOWS = "C:/Windows/Fonts"


def _font(dejavu: str, windows: str) -> str:
    """DejaVu on Linux; the matching Windows core font (Vietnamese-capable) elsewhere."""
    linux = f"{_DEJAVU}/{dejavu}"
    return linux if Path(linux).is_file() else f"{_WINDOWS}/{windows}"


FONT_SANS = _font("DejaVuSans.ttf", "arial.ttf")
FONT_SERIF = _font("DejaVuSerif.ttf", "times.ttf")
FONT_MONO = _font("DejaVuSansMono.ttf", "cour.ttf")

VI_LINES = [
    "Cộng hòa xã hội chủ nghĩa Việt Nam",
    "Độc lập – Tự do – Hạnh phúc",
    "Thành phố Hồ Chí Minh, Đà Nẵng, Hà Nội",
    "Quyết định số 123/QĐ-UBND ngày 05/12/2026",
    "Nguyễn Thị Thu Hương – Trần Đức Thịnh",
]


def nfc(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def make_pdf(
    path: Path, pages: list[str] | int = 3, toc: list[list[Any]] | None = None, fonts: bool = False
) -> Path:
    """`pages` is a list of page texts, or a count (then each page says 'Trang n: <vi line>')."""
    texts = (
        pages
        if isinstance(pages, list)
        else [f"Trang {i + 1}: {VI_LINES[i % len(VI_LINES)]}" for i in range(pages)]
    )
    doc = pymupdf.open()
    for i, text in enumerate(texts):
        page = doc.new_page()
        font = (FONT_SANS, FONT_SERIF, FONT_MONO)[i % 3] if fonts else FONT_SANS
        page.insert_text((72, 100), text, fontname=f"f{i % 3}", fontfile=font, fontsize=14)
    if toc:
        doc.set_toc(toc)
    doc.subset_fonts()
    doc.save(path, garbage=3, deflate=True)
    doc.close()
    return path


def make_scan_pdf(path: Path, pages: int = 2, size: tuple[int, int] = (1240, 1754)) -> Path:
    """Image-only PDF (a 'scan'): noisy RGB PNG per page, so compression has work to do."""
    rng = random.Random(7)
    doc = pymupdf.open()
    for _ in range(pages):
        noise = bytes(rng.randrange(256) for _ in range(size[0] * size[1] // 8))
        raw = (noise * 24)[: size[0] * size[1] * 3]
        buf = io.BytesIO()
        Image.frombytes("RGB", size, raw).save(buf, "PNG")
        page = doc.new_page(width=595, height=842)
        page.insert_image(page.rect, stream=buf.getvalue())
    doc.save(path)
    doc.close()
    return path


def make_image(
    path: Path,
    fmt: str = "PNG",
    size: tuple[int, int] = (320, 200),
    exif_orientation: int | None = None,
) -> Path:
    im = Image.new("RGB", size, (200, 40, 40))
    for x in range(0, size[0], 20):
        for y in range(0, size[1], 20):
            if (x // 20 + y // 20) % 2:
                im.putpixel((x, y), (20, 20, 200))
    kwargs: dict[str, Any] = {}
    if exif_orientation:
        exif = Image.Exif()
        exif[274] = exif_orientation
        kwargs["exif"] = exif
    im.save(path, fmt, **kwargs)
    return path


def page_texts(path: Path) -> list[str]:
    with pymupdf.open(path) as doc:
        return [nfc(p.get_text()) for p in doc]
