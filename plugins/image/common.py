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
COLOR: dict[str, JsonValue] = {"format": "color"}


def stem(path: Path) -> str:
    return path.stem or "image"


def similarity(a: Path, b: Path, background: str = "#ffffff") -> float:
    """Mean absolute difference (0-255) between two images, compared at a small fixed size."""
    import numpy as np

    def thumb(path: Path) -> np.ndarray:
        with Image.open(path) as im:
            im.seek(0)
            rgb = imaging.flatten(im.copy(), background).resize((64, 64), Image.Resampling.BILINEAR)
        return np.asarray(rgb, dtype=np.float32)

    return float(np.abs(thumb(a) - thumb(b)).mean())
