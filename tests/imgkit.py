"""Builders for test images (no binary fixtures in git)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw


def photo(size: tuple[int, int] = (320, 240), alpha: bool = False) -> Image.Image:
    """Smooth gradient + a few shapes: compresses like a photo and shows orientation."""
    w, h = size
    x = np.linspace(0, 255, w, dtype=np.uint8)[None, :].repeat(h, 0)
    y = np.linspace(0, 255, h, dtype=np.uint8)[:, None].repeat(w, 1)
    arr = np.dstack([x, y, 255 - x // 2]).astype(np.uint8)
    im = Image.fromarray(arr, "RGB")
    d = ImageDraw.Draw(im)
    d.rectangle(
        (8, 8, w // 3, h // 4), fill=(255, 0, 0)
    )  # red block top-left: shows flips/rotations
    d.ellipse((w // 2, h // 2, w - 10, h - 10), fill=(0, 0, 255))
    if alpha:
        a = Image.new("L", size, 255)
        ImageDraw.Draw(a).rectangle((0, 0, w // 4, h // 4), fill=0)  # transparent top-left corner
        im = im.convert("RGBA")
        im.putalpha(a)
    return im


def make(path: Path, fmt: str, size: tuple[int, int] = (320, 240), **kw: Any) -> Path:
    """Write a test image. kw: alpha, orientation (EXIF), gps (bool), artist (str)."""
    im = photo(size, alpha=kw.pop("alpha", False))
    save: dict[str, Any] = {}
    exif = Image.Exif()
    if kw.get("orientation"):
        exif[274] = kw["orientation"]
    if kw.get("artist"):
        exif[315] = kw["artist"]
    if kw.get("gps"):
        gps = exif.get_ifd(0x8825)
        gps[1], gps[2], gps[3], gps[4] = "N", (10.0, 46.0, 12.0), "E", (106.0, 40.0, 30.0)
        exif[0x8825] = gps
    if len(exif):
        save["exif"] = exif.tobytes()
    if fmt in ("JPEG", "WEBP", "AVIF", "HEIF"):
        im = im.convert("RGB") if fmt == "JPEG" else im
        save["quality"] = 92
    im.save(path, fmt, **save)
    return path


def document(size: tuple[int, int] = (900, 1200), lines: int = 14) -> np.ndarray:
    """A white page with black 'text line' bars, BGR."""
    page = np.full((size[1], size[0], 3), 255, np.uint8)
    for i in range(lines):
        y = 120 + i * 60
        cv2.rectangle(page, (90, y), (size[0] - 90 - (i % 3) * 120, y + 22), (20, 20, 20), -1)
    return page


def tilt(
    page: np.ndarray, degrees: float, canvas: tuple[int, int] = (1300, 1500), bg: int = 255
) -> np.ndarray:
    """Rotate a page by `degrees` on a canvas (a flat scan with skew)."""
    h, w = page.shape[:2]
    out = np.full((canvas[1], canvas[0], 3), bg, np.uint8)
    out[
        (canvas[1] - h) // 2 : (canvas[1] - h) // 2 + h,
        (canvas[0] - w) // 2 : (canvas[0] - w) // 2 + w,
    ] = page
    m = cv2.getRotationMatrix2D((canvas[0] / 2, canvas[1] / 2), degrees, 1.0)
    return np.asarray(cv2.warpAffine(out, m, canvas, borderValue=(bg, bg, bg)))


def photographed(page: np.ndarray, canvas: tuple[int, int] = (1400, 1500)) -> np.ndarray:
    """The page lying on a dark desk, seen by a real pinhole camera (f=1300 px, principal point at
    the centre) tilted 28° / -18°: genuine perspective distortion, not an arbitrary quad."""
    h, w = page.shape[:2]
    f, cx, cy = 1300.0, canvas[0] / 2, canvas[1] / 2
    ax, ay = np.radians(28), np.radians(-18)
    rx = np.array([[1, 0, 0], [0, np.cos(ax), -np.sin(ax)], [0, np.sin(ax), np.cos(ax)]])
    ry = np.array([[np.cos(ay), 0, np.sin(ay)], [0, 1, 0], [-np.sin(ay), 0, np.cos(ay)]])
    corners = np.array(
        [[-w / 2, -h / 2, 0], [w / 2, -h / 2, 0], [w / 2, h / 2, 0], [-w / 2, h / 2, 0]]
    )
    cam = corners @ (ry @ rx).T + np.array([0, 0, 1900.0])
    dst = np.float32([[f * x / z + cx, f * y / z + cy] for x, y, z in cam])
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    m = cv2.getPerspectiveTransform(src, dst)
    desk = np.full((canvas[1], canvas[0], 3), 55, np.uint8)
    warped = cv2.warpPerspective(page, m, canvas, borderValue=(55, 55, 55))
    mask = cv2.warpPerspective(np.full((h, w), 255, np.uint8), m, canvas)
    desk[mask > 0] = warped[mask > 0]
    return desk


def bar_angle(img: np.ndarray) -> float:
    """Orientation (degrees from horizontal, in [-45, 45]) of the longest dark bar. Independent of
    the production skew estimator."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    _, ink = cv2.threshold(gray, 100, 255, cv2.THRESH_BINARY_INV)
    ink = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(ink, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best = max(contours, key=lambda c: max(cv2.minAreaRect(c)[1]))
    (_, _), (rw, rh), angle = cv2.minAreaRect(best)
    if rw < rh:
        angle -= 90
    while angle < -45:
        angle += 90
    while angle > 45:
        angle -= 90
    return float(angle)
