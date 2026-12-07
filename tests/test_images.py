from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

from core.errors import OperationFailed, ValidationFailed
from tests import imgkit
from tests.pdfkit import page_texts
from tests.test_pdf_ops import run


def px(path: Path, xy: tuple[int, int]) -> tuple[int, ...]:
    with Image.open(path) as im:
        return tuple(im.convert("RGBA").getpixel(xy))


def size(path: Path) -> tuple[int, int]:
    with Image.open(path) as im:
        return im.size


# --- convert ----------------------------------------------------------------------------------
FORMATS = {"png": "PNG", "jpg": "JPEG", "webp": "WEBP", "avif": "AVIF", "tiff": "TIFF",
           "bmp": "BMP", "gif": "GIF", "heic": "HEIF"}  # fmt: skip


@pytest.mark.parametrize("src_fmt", ["PNG", "JPEG", "WEBP", "AVIF", "HEIF", "TIFF", "BMP", "GIF"])
@pytest.mark.parametrize("target", ["png", "jpg", "webp", "avif", "tiff", "bmp", "gif", "heic"])
def test_convert_matrix(tmp_path: Path, src_fmt: str, target: str) -> None:
    ext = {"JPEG": "jpg", "HEIF": "heic"}.get(src_fmt, src_fmt.lower())
    src = imgkit.make(tmp_path / f"in.{ext}", src_fmt)
    (out,), report = run("image.convert", [src], {"target": target}, tmp_path)
    assert out.suffix == f".{target}" and out.stem == "in"
    with Image.open(out) as im:
        assert im.format == FORMATS[target] and im.size == (320, 240)
    assert report.ok, report


def test_alpha_to_jpg_flattens_on_background(tmp_path: Path) -> None:
    src = imgkit.make(tmp_path / "a.png", "PNG", alpha=True)
    (out,), _ = run("image.convert", [src], {"target": "jpg", "background": "#00ff00"}, tmp_path)
    r, g, b, _ = px(out, (3, 3))  # the transparent corner shows the chosen colour
    assert g > 200 and r < 60 and b < 60


def test_exif_orientation_applied_and_metadata_choice(tmp_path: Path) -> None:
    src = imgkit.make(tmp_path / "o.jpg", "JPEG", orientation=6, artist="Nguyen Van An", gps=True)
    (kept,), _ = run("image.convert", [src], {"target": "png"}, tmp_path / "k")
    assert size(kept) == (240, 320)  # rotated upright: 320x240 stored, orientation 6 = 90° cw
    with Image.open(kept) as im:
        exif = im.getexif()
        assert exif.get(274, 1) == 1 and exif.get(315) == "Nguyen Van An"
    (clean,), _ = run(
        "image.convert", [src], {"target": "png", "keep_metadata": False}, tmp_path / "c"
    )
    with Image.open(clean) as im:
        assert len(im.getexif()) == 0


def test_svg_to_png(tmp_path: Path) -> None:
    svg = tmp_path / "v.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="100" height="50">'
                   '<rect width="100" height="50" fill="#ff0000"/></svg>')  # fmt: skip
    (out,), _ = run("image.convert", [svg], {"target": "png", "svg_dpi": 192}, tmp_path)
    assert size(out) == (200, 100) and px(out, (5, 5))[:3] == (255, 0, 0)


def test_multipage_tiff_splits_into_pages(tmp_path: Path) -> None:
    a, b = imgkit.photo((200, 100)), imgkit.photo((200, 100)).rotate(180)
    tif = tmp_path / "scan.tiff"
    a.save(tif, "TIFF", save_all=True, append_images=[b])
    outs, report = run("image.convert", [tif], {"target": "png"}, tmp_path)
    assert [o.name for o in outs] == ["scan_p001.png", "scan_p002.png"] and report.ok


def test_corrupt_and_oversized_images(tmp_path: Path) -> None:
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"\x89PNG\r\n\x1a\n" + b"junk" * 50)
    with pytest.raises(OperationFailed):
        run("image.convert", [bad], {"target": "jpg"}, tmp_path)
    big = imgkit.make(tmp_path / "big.png", "PNG", (400, 300))
    from core.config import get_settings

    s = get_settings()
    old = s.max_image_pixels
    s.max_image_pixels = 1000
    try:
        with pytest.raises(OperationFailed, match="too large"):
            run("image.convert", [big], {"target": "jpg"}, tmp_path / "o")
    finally:
        s.max_image_pixels = old


# --- edit ops ---------------------------------------------------------------------------------
def test_rotate_exact_and_free(tmp_path: Path) -> None:
    src = imgkit.make(tmp_path / "r.png", "PNG")  # red block top-left
    (cw,), _ = run("image.rotate", [src], {"angle": 90}, tmp_path / "a")
    assert size(cw) == (240, 320) and px(cw, (205, 50))[:3] == (255, 0, 0)  # block → top-right
    (ccw,), _ = run("image.rotate", [src], {"angle": -90}, tmp_path / "b")
    assert px(ccw, (30, 260))[:3] == (255, 0, 0)  # block → bottom-left
    (free,), _ = run("image.rotate", [src], {"angle": 30, "background": "#00ff00"}, tmp_path / "c")
    assert size(free)[0] > 320 and px(free, (0, 0))[:3] == (0, 255, 0)


def test_flip(tmp_path: Path) -> None:
    src = imgkit.make(tmp_path / "f.png", "PNG")
    (h,), _ = run("image.flip", [src], {"direction": "horizontal"}, tmp_path / "h")
    assert px(h, (260, 30))[:3] == (255, 0, 0)
    (v,), _ = run("image.flip", [src], {"direction": "vertical"}, tmp_path / "v")
    assert px(v, (50, 200))[:3] == (255, 0, 0)


def test_crop_and_validation(tmp_path: Path) -> None:
    src = imgkit.make(tmp_path / "c.png", "PNG")
    (out,), _ = run("image.crop", [src], {"left_pct": 25, "right_pct": 25, "top_pct": 50}, tmp_path)
    assert size(out) == (160, 120)
    with pytest.raises(ValidationFailed):
        run("image.crop", [src], {"left_pct": 60, "right_pct": 40}, tmp_path / "x")


def test_resize_modes(tmp_path: Path) -> None:
    src = imgkit.make(tmp_path / "s.png", "PNG")
    assert size(
        run("image.resize", [src], {"mode": "fit", "width": 160}, tmp_path / "1")[0][0]
    ) == (160, 120)
    assert size(
        run("image.resize", [src], {"mode": "exact", "width": 50, "height": 50}, tmp_path / "2")[0][
            0
        ]
    ) == (50, 50)
    assert size(
        run("image.resize", [src], {"mode": "percent", "percent": 50}, tmp_path / "3")[0][0]
    ) == (160, 120)
    # only_shrink: a bigger target leaves the picture alone
    assert size(
        run("image.resize", [src], {"mode": "fit", "width": 1000}, tmp_path / "4")[0][0]
    ) == (320, 240)
    assert size(
        run(
            "image.resize",
            [src],
            {"mode": "fit", "width": 1000, "only_shrink": False},
            tmp_path / "5",
        )[0][0]
    ) == (1000, 750)


def test_adjust_brightness_contrast(tmp_path: Path) -> None:
    src = imgkit.make(tmp_path / "a.png", "PNG")
    base = px(src, (100, 120))[:3]
    (up,), _ = run("image.adjust", [src], {"brightness": 40}, tmp_path / "u")
    (dn,), _ = run("image.adjust", [src], {"brightness": -40}, tmp_path / "d")
    assert sum(px(up, (100, 120))[:3]) > sum(base) > sum(px(dn, (100, 120))[:3])


def test_compress_jpeg_smaller_and_never_bigger(tmp_path: Path) -> None:
    src = imgkit.make(tmp_path / "p.jpg", "JPEG", (1200, 900), artist="x")
    (out,), report = run("image.compress", [src], {"quality": 40, "max_dimension": 600}, tmp_path)
    assert out.stat().st_size < src.stat().st_size and size(out) == (600, 450)
    assert report.details["size_after"] < report.details["size_before"]
    # already tiny + high quality: the original comes back instead of something larger
    small = imgkit.make(tmp_path / "t.png", "PNG", (48, 48))
    (same,), report2 = run("image.compress", [small], {"quality": 100}, tmp_path / "t")
    assert same.stat().st_size <= small.stat().st_size and report2.ok


def test_edit_refuses_multiframe(tmp_path: Path) -> None:
    tif = tmp_path / "m.tiff"
    imgkit.photo((50, 50)).save(tif, "TIFF", save_all=True, append_images=[imgkit.photo((50, 50))])
    with pytest.raises(OperationFailed, match="frames"):
        run("image.rotate", [tif], {"angle": 90}, tmp_path)


# --- metadata ---------------------------------------------------------------------------------
def test_strip_metadata_jpeg_is_lossless_and_keeps_orientation(tmp_path: Path) -> None:
    src = imgkit.make(tmp_path / "g.jpg", "JPEG", orientation=6, gps=True, artist="Tran Thi Anh")
    with Image.open(src) as im:
        assert im.getexif().get_ifd(0x8825)
    (out,), report = run("image.strip_metadata", [src], {}, tmp_path)
    with Image.open(out) as im:
        exif = im.getexif()
        assert not exif.get_ifd(0x8825) and 315 not in exif and exif.get(274) == 6
    # pixels identical: decode both without orientation
    a, b = np.asarray(Image.open(src).convert("RGB")), np.asarray(Image.open(out).convert("RGB"))
    assert np.array_equal(a, b)
    assert report.ok, report


def test_strip_metadata_png_and_webp(tmp_path: Path) -> None:
    for fmt, ext in (("PNG", "png"), ("WEBP", "webp")):
        src = imgkit.make(tmp_path / f"m.{ext}", fmt, artist="secret", gps=True)
        (out,), report = run("image.strip_metadata", [src], {}, tmp_path / ext)
        with Image.open(out) as im:
            assert len(im.getexif()) == 0
        assert report.ok, report


# --- deskew -----------------------------------------------------------------------------------
@pytest.mark.parametrize("angle", [-7.0, 4.0, 11.0])
def test_deskew_rotate_mode_straightens_scan(tmp_path: Path, angle: float) -> None:
    skewed = imgkit.tilt(imgkit.document(), angle)
    src = tmp_path / "scan.png"
    cv2.imwrite(str(src), skewed)
    assert abs(imgkit.bar_angle(skewed)) > 3
    (out,), _ = run("image.deskew", [src], {"mode": "rotate"}, tmp_path)
    assert abs(imgkit.bar_angle(cv2.imread(str(out)))) < 0.8


def test_deskew_perspective_flattens_photographed_page(tmp_path: Path) -> None:
    shot = imgkit.photographed(imgkit.document())
    src = tmp_path / "photo.jpg"
    cv2.imwrite(str(src), shot)
    (out,), _ = run("image.deskew", [src], {"mode": "perspective"}, tmp_path)
    flat = cv2.imread(str(out))
    h, w = flat.shape[:2]
    assert 0.68 < w / h < 0.82  # an upright A4-ish page, not the whole desk
    assert flat[: h // 25, : w // 25].mean() > 190  # corners are paper, not desk
    assert abs(imgkit.bar_angle(flat)) < 1.5


def test_deskew_enhance_bw(tmp_path: Path) -> None:
    src = tmp_path / "d.png"
    cv2.imwrite(str(src), imgkit.tilt(imgkit.document(), 3))
    (out,), _ = run("image.deskew", [src], {"mode": "rotate", "enhance": "bw"}, tmp_path)
    vals = np.unique(np.asarray(Image.open(out).convert("L")))
    assert len(vals) <= 3


# --- images → pdf -----------------------------------------------------------------------------
def test_images_to_pdf_mixed_inputs(tmp_path: Path) -> None:
    jpg = imgkit.make(tmp_path / "a.jpg", "JPEG")
    png = imgkit.make(tmp_path / "b.png", "PNG", alpha=True)
    heic = imgkit.make(tmp_path / "c.heic", "HEIF")
    tif = tmp_path / "d.tiff"
    imgkit.photo((100, 100)).save(
        tif, "TIFF", save_all=True, append_images=[imgkit.photo((100, 100))] * 2
    )
    (out,), report = run("image.to_pdf", [jpg, png, heic, tif], {"page_size": "a4"}, tmp_path)
    assert len(page_texts(out)) == 6 and report.ok, report
