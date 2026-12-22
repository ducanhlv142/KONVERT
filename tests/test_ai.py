"""Local AI: background removal. Needs the model files (see docs/LIMITATIONS.md); skipped if missing."""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter

from core.adapters import matting
from core.errors import OperationFailed
from tests.test_pdf_ops import run

needs_fast = pytest.mark.skipif(
    not matting.available("fast"), reason="U²-Net (fast) is not installed"
)
needs_quality = pytest.mark.skipif(
    not matting.available("quality"), reason="U²-Net (quality) is not installed"
)

W, H = 480, 360
CENTRE, RADIUS = (240, 175), 105


def subject_mask() -> np.ndarray:
    """The ground truth: where the ball is."""
    yy, xx = np.mgrid[0:H, 0:W]
    return ((xx - CENTRE[0]) ** 2 + (yy - CENTRE[1]) ** 2) <= RADIUS**2


def make_photo(path: Path) -> Path:
    """A shaded red ball with a soft shadow on a light grey gradient: an easy but real subject."""
    yy, xx = np.mgrid[0:H, 0:W]
    shade = (200 + 30 * (yy / H)).astype(np.uint8)
    bg = Image.fromarray(np.dstack([shade, shade, shade - 6]), "RGB")
    shadow = Image.new("L", (W, H), 0)
    ImageDraw.Draw(shadow).ellipse((CENTRE[0] - 95, 255, CENTRE[0] + 120, 300), fill=120)
    bg.paste((60, 60, 60), mask=shadow.filter(ImageFilter.GaussianBlur(12)))
    d = np.sqrt((xx - CENTRE[0] + 30) ** 2 + (yy - CENTRE[1] + 30) ** 2)
    light = np.clip(1.15 - d / 190, 0.25, 1.0)
    ball = np.dstack([225 * light, 35 * light, 40 * light]).clip(0, 255).astype(np.uint8)
    out = np.asarray(bg).copy()
    m = subject_mask()
    out[m] = ball[m]
    Image.fromarray(out, "RGB").save(path, quality=95)
    return path


def iou(a: np.ndarray, b: np.ndarray) -> float:
    return float((a & b).sum() / max((a | b).sum(), 1))


@needs_fast
def test_ball_is_cut_out_with_transparency(tmp_path: Path) -> None:
    src = make_photo(tmp_path / "ball.jpg")
    (out,), report = run("image.remove_background", [src], {"model": "fast"}, tmp_path)
    assert out.name == "ball_nobg.png" and report.ok, report
    with Image.open(out) as im:
        assert im.mode == "RGBA" and im.size == (W, H)
        alpha = np.asarray(im)[:, :, 3]
        original = np.asarray(Image.open(src).convert("RGB"))
        kept = np.asarray(im)[:, :, :3]
    found = alpha > 127
    assert iou(found, subject_mask()) > 0.93, iou(found, subject_mask())
    assert alpha[5, 5] == 0 and alpha[CENTRE[1], CENTRE[0]] >= 250  # corner gone, centre kept
    inside = alpha == 255
    assert np.array_equal(kept[inside], original[inside])  # the subject's pixels are untouched


@needs_quality
def test_quality_model_and_colour_background(tmp_path: Path) -> None:
    src = make_photo(tmp_path / "ball.jpg")
    params = {"model": "quality", "fill": "colour", "background": "#00ff00"}
    (out,), report = run("image.remove_background", [src], params, tmp_path)
    assert out.suffix == ".jpg" and report.ok, report
    with Image.open(out) as im:
        rgb = np.asarray(im.convert("RGB")).astype(int)
    assert rgb[5, 5, 1] > 200 and rgb[5, 5, 0] < 60  # background is now green
    assert rgb[CENTRE[1], CENTRE[0], 0] > 150  # the red ball is still there
    assert abs(float((rgb[:, :, 1] > 200).mean()) - (1 - subject_mask().mean())) < 0.12


@needs_fast
def test_empty_picture_is_reported(tmp_path: Path) -> None:
    src = tmp_path / "plain.png"
    Image.new("RGB", (200, 150), (240, 240, 240)).save(src)
    (_,), report = run("image.remove_background", [src], {"model": "fast"}, tmp_path)
    # A blank picture has no subject: either nothing or everything is kept, and we must say so.
    assert not report.ok and report.warnings, report


def test_missing_model_is_explained(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KONVERT_MODELS_DIR", str(tmp_path / "nothing-here"))
    from core.config import get_settings

    get_settings.cache_clear()
    try:
        src = tmp_path / "a.png"
        Image.new("RGB", (50, 50), "white").save(src)
        with pytest.raises(OperationFailed, match="not installed"):
            run("image.remove_background", [src], {"model": "fast"}, tmp_path)
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_damaged_model_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / matting.MODELS["fast"].file).write_bytes(b"not a model")
    monkeypatch.setenv("KONVERT_MODELS_DIR", str(tmp_path / "models"))
    from core.config import get_settings

    get_settings.cache_clear()
    try:
        src = tmp_path / "a.png"
        Image.new("RGB", (50, 50), "white").save(src)
        with pytest.raises(OperationFailed, match="damaged"):
            run("image.remove_background", [src], {"model": "fast"}, tmp_path)
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


@needs_fast
def test_animated_file_is_refused(tmp_path: Path) -> None:
    src = tmp_path / "anim.gif"
    frames = [Image.new("RGB", (40, 40), c) for c in ("red", "blue")]
    frames[0].save(src, save_all=True, append_images=frames[1:])
    with pytest.raises(OperationFailed, match="frames"):
        run("image.remove_background", [src], {"model": "fast"}, tmp_path)


def test_models_are_pinned() -> None:
    for model in matting.MODELS.values():
        assert len(model.sha256) == 64 and model.file.endswith(".onnx")
    assert os.environ.get("KONVERT_NO_MODEL_FETCH", "1")  # nothing downloads during tests
