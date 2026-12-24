"""Helpers shared by image operations."""

from __future__ import annotations

from pathlib import Path

from PIL import Image
from pydantic.types import JsonValue

from core.adapters import imaging

RASTER_TYPES = [
    "image/jpeg", "image/png", "image/webp", "image/avif",
    "image/heic", "image/tiff", "image/bmp", "image/gif",
]  # fmt: skip
# Formats that can be read but are not offered as input of the editing tools.
READ_ONLY_TYPES = [
    "image/vnd.microsoft.icon", "image/icns", "image/jp2", "image/x-tga", "image/qoi",
    "image/x-portable-anymap", "image/x-pcx", "image/vnd.adobe.photoshop", "image/vnd.ms-dds",
]  # fmt: skip
COLOR: dict[str, JsonValue] = {"format": "color"}


def stem(path: Path) -> str:
    return path.stem or "image"


def similarity(a: Path, b: Path, background: str = "#ffffff", *, squared: bool = False) -> float:
    """Mean absolute difference (0-255) between two images, compared at a small fixed size.

    `squared`: `b` is an icon, so compare with `a` centred on a square."""
    import numpy as np

    def thumb(path: Path, pad: bool = False) -> np.ndarray:
        with Image.open(path) as im:
            if im.format not in ("PSD", "ICO", "ICNS"):
                im.seek(0)
            picture = imaging.to_srgb(im.copy(), im.info.get("icc_profile"))
        if pad:
            picture = imaging.square(picture)
        rgb = imaging.flatten(picture, background).resize((64, 64), Image.Resampling.BILINEAR)
        return np.asarray(rgb, dtype=np.float32)

    return float(np.abs(thumb(a, squared) - thumb(b)).mean())
