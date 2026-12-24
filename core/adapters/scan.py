"""Document-photo clean-up with OpenCV: find the page outline, flatten perspective, remove skew."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

from core.adapters import imaging
from core.errors import OperationFailed

_WORK_SIDE = 1000  # detection runs on a downscaled copy


def straighten(im: Image.Image, mode: str, enhance: str) -> Image.Image:
    """mode: auto | perspective | rotate. enhance: none | grayscale | bw."""
    bgr = cv2.cvtColor(np.asarray(imaging.flatten(im)), cv2.COLOR_RGB2BGR)
    quad = _find_page(bgr) if mode in ("auto", "perspective") else None
    if mode == "perspective" and quad is None:
        raise OperationFailed(
            "No page outline was found. Try “Straighten a scan”, or photograph the page on a darker surface."
        )
    if quad is not None:
        bgr = _warp(bgr, quad)
    if mode in ("auto", "rotate"):
        angle = _skew_angle(bgr)
        if abs(angle) >= 0.1:
            bgr = _rotate(bgr, angle)
    if enhance != "none":
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        if enhance == "bw":
            gray = cv2.adaptiveThreshold(
                gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 35, 15
            )
        return Image.fromarray(gray)
    return Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))


def tilt_of(path: Path) -> float:
    """Estimated tilt of the text lines of an image, in degrees (0 if there is nothing to measure).
    Only angles up to 15 degrees are searched."""
    with Image.open(path) as im:
        gray = np.asarray(im.convert("L"))
    return abs(_skew_angle(cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)))


def _order(pts: np.ndarray) -> np.ndarray:
    """Top-left, top-right, bottom-right, bottom-left."""
    s, d = pts.sum(axis=1), np.diff(pts, axis=1).ravel()
    return np.array(
        [pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]],
        dtype=np.float32,
    )


def _find_page(bgr: np.ndarray) -> np.ndarray | None:
    """Corners (in full-resolution pixels) of the largest 4-sided region, or None."""
    h, w = bgr.shape[:2]
    scale = _WORK_SIDE / max(h, w) if max(h, w) > _WORK_SIDE else 1.0
    small = (
        cv2.resize(bgr, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        if scale < 1
        else bgr
    )
    gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (7, 7), 0)
    area_total = small.shape[0] * small.shape[1]

    candidates: list[np.ndarray] = []
    _, bright = cv2.threshold(
        gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU
    )  # page brighter than desk
    edges = cv2.dilate(cv2.Canny(gray, 40, 120), np.ones((3, 3), np.uint8), iterations=1)
    for mask in (bright, edges):
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:5]:
            area = cv2.contourArea(contour)
            if not 0.2 * area_total < area < 0.98 * area_total:
                continue
            peri = cv2.arcLength(contour, True)
            approx = cv2.approxPolyDP(contour, 0.02 * peri, True)
            if len(approx) == 4 and cv2.isContourConvex(approx):
                candidates.append(approx.reshape(4, 2).astype(np.float32))
                break
        if candidates:
            break
    if not candidates:
        return None
    return _order(candidates[0] / scale)


def _aspect_ratio(quad: np.ndarray, size: tuple[int, int]) -> float | None:
    """Width/height of the flat rectangle seen as `quad` (Zhang & He, 2007): a pinhole camera with
    its principal point at the image centre and square pixels. None if the geometry is degenerate
    (e.g. the camera looks straight at the page), in which case edge lengths are good enough."""
    w, h = size
    u0, v0 = w / 2, h / 2
    tl, tr, br, bl = (np.array([x, y, 1.0]) for x, y in quad)
    m1, m2, m3, m4 = tl, tr, bl, br
    try:
        k2 = np.dot(np.cross(m1, m4), m3) / np.dot(np.cross(m2, m4), m3)
        k3 = np.dot(np.cross(m1, m4), m2) / np.dot(np.cross(m3, m4), m2)
        n2, n3 = k2 * m2 - m1, k3 * m3 - m1
        denom = n2[2] * n3[2]
        f2 = (
            -(
                (n2[0] * n3[0] - (n2[0] * n3[2] + n2[2] * n3[0]) * u0 + denom * u0**2)
                + (n2[1] * n3[1] - (n2[1] * n3[2] + n2[2] * n3[1]) * v0 + denom * v0**2)
            )
            / denom
        )
    except (FloatingPointError, ZeroDivisionError):
        return None
    if not np.isfinite(f2) or f2 <= 0:
        return None
    a_inv = np.linalg.inv(np.array([[np.sqrt(f2), 0, u0], [0, np.sqrt(f2), v0], [0, 0, 1]]))
    q = a_inv.T @ a_inv
    num, den = float(n2 @ q @ n2), float(n3 @ q @ n3)
    if num <= 0 or den <= 0:
        return None
    ratio = float(np.sqrt(num / den))
    return ratio if 0.2 < ratio < 5 else None


def _warp(bgr: np.ndarray, quad: np.ndarray) -> np.ndarray:
    tl, tr, br, bl = quad
    edge_w = max(np.linalg.norm(br - bl), np.linalg.norm(tr - tl))
    edge_h = max(np.linalg.norm(tr - br), np.linalg.norm(tl - bl))
    ratio = _aspect_ratio(quad, (bgr.shape[1], bgr.shape[0]))
    if ratio is None:
        width, height = int(round(edge_w)), int(round(edge_h))
    else:  # keep the pixel density of the longer side, take the true proportions
        if edge_w / edge_h > ratio:
            width, height = int(round(edge_w)), int(round(edge_w / ratio))
        else:
            width, height = int(round(edge_h * ratio)), int(round(edge_h))
    dst = np.array(
        [[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], dtype=np.float32
    )
    matrix = cv2.getPerspectiveTransform(quad, dst)
    return np.asarray(cv2.warpPerspective(bgr, matrix, (width, height), flags=cv2.INTER_CUBIC))


def _skew_angle(bgr: np.ndarray) -> float:
    """Degrees (counter-clockwise positive) to rotate so text lines become horizontal."""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    scale = 800 / max(gray.shape) if max(gray.shape) > 800 else 1.0
    if scale < 1:
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    _, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    if ink.mean() < 0.5:  # (almost) nothing to measure
        return 0.0

    def score(angle: float) -> float:
        rotated = _rotate_gray(ink, angle)
        return float(np.var(rotated.sum(axis=1, dtype=np.float64)))

    coarse = max(np.arange(-15.0, 15.01, 1.0), key=score)
    fine = max(np.arange(coarse - 1.0, coarse + 1.01, 0.1), key=score)
    return float(fine) if score(fine) > score(0.0) * 1.02 else 0.0


def _rotate_gray(img: np.ndarray, angle: float) -> np.ndarray:
    h, w = img.shape[:2]
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return np.asarray(cv2.warpAffine(img, matrix, (w, h), flags=cv2.INTER_LINEAR, borderValue=0))


def _rotate(bgr: np.ndarray, angle: float) -> np.ndarray:
    h, w = bgr.shape[:2]
    matrix: Any = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    cos, sin = abs(matrix[0, 0]), abs(matrix[0, 1])
    nw, nh = int(h * sin + w * cos), int(h * cos + w * sin)
    matrix[0, 2] += nw / 2 - w / 2
    matrix[1, 2] += nh / 2 - h / 2
    return np.asarray(
        cv2.warpAffine(bgr, matrix, (nw, nh), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))
    )
