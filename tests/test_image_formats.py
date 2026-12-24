"""Icon, print, web and game picture formats, colour profiles and moving pictures."""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np
import pymupdf
import pytest
from PIL import Image, ImageCms, ImageDraw

from core.adapters import imaging
from core.detect import detect
from core.errors import OperationFailed
from tests import imgkit
from tests.test_pdf_ops import run

SOURCES = {"ico": "ICO", "icns": "ICNS", "jp2": "JPEG2000", "tga": "TGA", "ppm": "PPM",
           "qoi": "QOI", "pcx": "PCX", "dds": "DDS"}  # fmt: skip


def pixels(path: Path) -> np.ndarray:
    with Image.open(path) as im:
        return np.asarray(im.convert("RGB"), dtype=np.int16)


def write_psd(path: Path, im: Image.Image) -> Path:
    """The smallest valid PSD: 8-bit RGB, no layers, uncompressed merged picture."""
    head = struct.pack(">4sH6sHIIHH", b"8BPS", 1, b"\0" * 6, 3, im.height, im.width, 8, 3)
    planes = b"".join(im.getchannel(c).tobytes() for c in "RGB")
    path.write_bytes(head + b"\0" * 12 + b"\0\0" + planes)
    return path


@pytest.mark.parametrize("ext", ["jp2", "tga", "ppm", "qoi"])
def test_lossless_there_and_back(tmp_path: Path, ext: str) -> None:
    src = imgkit.make(tmp_path / "ảnh.png", "PNG")
    (out,), report = run("image.convert", [src], {"target": ext}, tmp_path / "a")
    assert report.ok, report
    assert detect(out, out.name).extension == ext
    (back,), report = run("image.convert", [out], {"target": "png"}, tmp_path / "b")
    assert report.ok and np.array_equal(pixels(src), pixels(back))


@pytest.mark.parametrize("ext", sorted(SOURCES))
def test_every_new_source_is_recognised_and_read(tmp_path: Path, ext: str) -> None:
    src = tmp_path / f"in.{ext}"
    side = 1024 if ext == "icns" else 128  # Pillow always writes icons of every size up to 1024
    picture = imgkit.photo((side, side))
    picture.save(src, SOURCES[ext])
    found = detect(src, src.name)
    assert found.extension == ext and not found.extension_mismatch
    (out,), report = run("image.convert", [src], {"target": "png"}, tmp_path)
    assert report.ok, report
    assert np.abs(pixels(out) - np.asarray(picture, dtype=np.int16)).max() <= 8, ext


def test_transparency_survives(tmp_path: Path) -> None:
    src = imgkit.make(tmp_path / "a.png", "PNG", alpha=True)
    for ext in ("jp2", "tga", "qoi", "ico", "icns"):
        (out,), _ = run("image.convert", [src], {"target": ext}, tmp_path / ext)
        with Image.open(out) as im:
            rgba = im.convert("RGBA")
        top = (rgba.height - rgba.width * 240 // 320) // 2  # icons are padded to a square
        assert rgba.getpixel((2, top + 2))[3] == 0, ext
        assert rgba.getpixel((rgba.width // 2, rgba.height // 2))[3] == 255, ext
    (out,), _ = run(
        "image.convert", [src], {"target": "ppm", "background": "#00ff00"}, tmp_path / "ppm"
    )
    assert tuple(pixels(out)[2, 2]) == (0, 255, 0)


def test_icon_has_all_sizes_and_keeps_proportions(tmp_path: Path) -> None:
    src = tmp_path / "logo.png"
    Image.new("RGB", (400, 200), "#7357ff").save(src)
    (out,), report = run("image.convert", [src], {"target": "ico"}, tmp_path)
    assert any("256" in w for w in report.warnings) and len(report.warnings) == 1, report
    with Image.open(out) as im:
        assert im.info["sizes"] == {(s, s) for s in (16, 24, 32, 48, 64, 128, 256)}
        big = im.convert("RGBA")
    alpha = np.asarray(big.getchannel("A")) > 128
    rows, cols = np.where(alpha.any(1))[0], np.where(alpha.any(0))[0]
    assert (len(cols), len(rows)) == (256, 128)  # 2:1 as before, padded and not stretched
    small = tmp_path / "small.png"
    Image.new("RGB", (32, 32), "#7357ff").save(small)
    (out,), report = run("image.convert", [small], {"target": "ico"}, tmp_path / "s")
    with Image.open(out) as im:
        assert report.ok and max(im.info["sizes"]) == (32, 32)  # never enlarged


def test_psd_is_read_as_its_merged_picture(tmp_path: Path) -> None:
    picture = imgkit.photo()
    src = write_psd(tmp_path / "poster.psd", picture)
    assert detect(src, src.name).mime == "image/vnd.adobe.photoshop"
    (out,), report = run("image.convert", [src], {"target": "png"}, tmp_path)
    assert np.array_equal(pixels(out), np.asarray(picture)) and "Layers" in report.warnings[0]


def _swapped_profile() -> bytes:
    """A profile in which red and green are exchanged, so ignoring it cannot go unnoticed."""
    data = bytearray(ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
    for i in range(struct.unpack(">I", data[128:132])[0]):
        at = 132 + 12 * i
        name = {b"rXYZ": b"gXYZ", b"gXYZ": b"rXYZ"}.get(bytes(data[at : at + 4]))
        if name:
            data[at : at + 4] = name
    return bytes(data)


@pytest.mark.parametrize("ext", ["bmp", "tga", "jp2", "qoi", "ppm"])
def test_colours_are_converted_when_the_profile_cannot_be_kept(tmp_path: Path, ext: str) -> None:
    src = tmp_path / "wide.png"
    Image.new("RGB", (40, 40), (255, 0, 0)).save(src, icc_profile=_swapped_profile())
    (out,), report = run("image.convert", [src], {"target": ext}, tmp_path)
    red, green, _ = pixels(out)[5, 5]
    assert green > 240 and red < 15 and report.ok, (red, green, report)


def test_profile_is_kept_where_possible(tmp_path: Path) -> None:
    src = tmp_path / "wide.png"
    Image.new("RGB", (40, 40), (255, 0, 0)).save(src, icc_profile=_swapped_profile())
    (out,), _ = run("image.convert", [src], {"target": "webp"}, tmp_path)
    with Image.open(out) as im:
        assert im.info["icc_profile"] == _swapped_profile()


def _animation(path: Path) -> Path:
    frames = [Image.new("RGB", (60, 40), c) for c in ("red", "lime", "blue")]
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=[100, 250, 400], loop=0)
    return path


@pytest.mark.parametrize("target", ["webp", "png", "avif", "gif"])
def test_moving_pictures_keep_moving_at_the_same_speed(tmp_path: Path, target: str) -> None:
    src = _animation(tmp_path / ("a.webp" if target == "gif" else "a.gif"))
    (out,), report = run("image.convert", [src], {"target": target}, tmp_path)
    assert report.ok, report
    with Image.open(out) as im:
        assert im.n_frames == 3
        seen = []
        for i in range(3):
            im.seek(i)
            im.load()
            r, g, b = im.convert("RGB").getpixel((30, 20))
            seen.append((max(zip((r, g, b), "rgb", strict=True))[1], int(im.info["duration"])))
    assert seen == [("r", 100), ("g", 250), ("b", 400)]


def test_moving_picture_as_single_frames(tmp_path: Path) -> None:
    src = _animation(tmp_path / "a.gif")
    outs, _ = run("image.convert", [src], {"target": "png", "animation": "frames"}, tmp_path)
    assert [o.name for o in outs] == ["a_p001.png", "a_p002.png", "a_p003.png"]
    outs, _ = run("image.convert", [src], {"target": "jpg"}, tmp_path / "j")
    assert len(outs) == 3  # JPG cannot move


def test_postscript_is_never_opened(tmp_path: Path) -> None:
    """Pillow would hand an EPS to Ghostscript, whatever the file is called."""
    src = tmp_path / "x.png"
    imgkit.photo().save(src, "EPS")
    with pytest.raises(OperationFailed):
        run("image.convert", [src], {"target": "jpg"}, tmp_path)
    with pytest.raises(OperationFailed):
        imaging.thumbnail_png(src, 100)


def _disc(mode: str, outside: object, inside: object) -> Image.Image:
    im = Image.new(mode, (200, 160), outside)  # type: ignore[arg-type]
    ImageDraw.Draw(im).ellipse((40, 20, 160, 140), fill=inside)  # type: ignore[arg-type]
    return im


def _see_through(kind: str, folder: Path) -> Path:
    """A disc on a transparent ground, in the ways a PNG or GIF can say so."""
    palette = _disc("RGB", (1, 2, 3), (200, 40, 30)).quantize(8)
    corner = palette.getpixel((0, 0))
    picture, options = {
        "rgba": (_disc("RGBA", (0, 0, 0, 0), (200, 40, 30, 255)), {}),
        "grey": (_disc("LA", (0, 0), (90, 255)), {}),
        "colour key": (_disc("RGB", (1, 2, 3), (200, 40, 30)), {"transparency": (1, 2, 3)}),
        "grey key": (_disc("L", 7, 90), {"transparency": 7}),
        "palette": (palette, {"transparency": corner}),
        "soft palette": (
            palette,
            {"transparency": bytes(0 if i == corner else 255 for i in range(8))},
        ),
        "gif": (palette, {"transparency": corner}),
    }[kind]
    path = folder / ("a.gif" if kind == "gif" else "a.png")
    picture.save(path, **options)
    return path


@pytest.mark.parametrize(
    "kind", ["rgba", "grey", "colour key", "grey key", "palette", "soft palette", "gif"]
)
def test_a_transparent_ground_stays_transparent(tmp_path: Path, kind: str) -> None:
    src = _see_through(kind, tmp_path)
    steps: list[tuple[str, dict[str, object]]] = [
        ("image.convert", {"target": t}) for t in ("png", "gif", "webp", "avif", "tiff", "heic")
    ]
    steps += [("image.adjust", {"contrast": 10}), ("image.rotate", {"angle": 10})]
    for n, (op, params) in enumerate(steps):
        (out,), _ = run(op, [src], params, tmp_path / str(n))
        with Image.open(out) as im:
            rgba = im.convert("RGBA")
        assert rgba.getpixel((3, 3))[3] == 0, (op, params)
        assert rgba.getpixel((rgba.width // 2, rgba.height // 2))[3] == 255, (op, params)
    for target in ("bmp", "jpg"):
        (out,), report = run(
            "image.convert", [src], {"target": target, "background": "#00ff00"}, tmp_path / target
        )
        assert np.abs(pixels(out)[3, 3] - (0, 255, 0)).max() < 12 and report.ok, (target, report)


@pytest.mark.parametrize("kind", ["16-bit PNG", "16-bit TIFF", "32-bit TIFF", "float TIFF"])
def test_deep_greys_keep_their_brightness(tmp_path: Path, kind: str) -> None:
    """Pillow cuts everything above 255 off: scans of 16 bits came out white."""
    ramp = np.tile(np.arange(200) * 255 // 199, (160, 1))
    data = {
        "16-bit PNG": (ramp * 257).astype(np.uint16),
        "16-bit TIFF": (ramp * 257).astype(np.uint16),
        "32-bit TIFF": (ramp * 257).astype(np.int32),
        "float TIFF": (ramp / 255).astype(np.float32),
    }[kind]
    src = tmp_path / ("a.png" if "PNG" in kind else "a.tif")
    Image.fromarray(data).save(src)
    targets = ("jpg", "webp", "gif", "bmp", "qoi")
    outs = [run("image.convert", [src], {"target": t}, tmp_path / t)[0][0] for t in targets]
    outs += [run("image.adjust", [src], {"saturation": 1}, tmp_path / "adjust")[0][0]]
    for out in outs:
        assert np.abs(pixels(out)[..., 0] - ramp).max() <= 6, out
    (pdf,), _ = run("image.to_pdf", [src], {}, tmp_path / "pdf")
    with pymupdf.open(pdf) as doc:
        pix = doc[0].get_pixmap()
        shades = [pix.pixel(int(pix.width * x), 5)[0] for x in (0.1, 0.5, 0.9)]
    assert np.abs(np.array(shades) - (25, 128, 230)).max() <= 6, shades
    if kind != "float TIFF":  # nothing is lost where 16 bits fit
        (png,), report = run("image.convert", [src], {"target": "png"}, tmp_path / "png")
        with Image.open(png) as im:
            assert np.array_equal(np.asarray(im), ramp * 257) and report.ok


def test_an_edited_tiff_does_not_keep_the_old_storage_tags(tmp_path: Path) -> None:
    src = tmp_path / "fax.tif"
    page = Image.new("1", (200, 160), 1)
    ImageDraw.Draw(page).rectangle((40, 40, 160, 120), fill=0)
    page.save(src, compression="group4", dpi=(200, 200), description="Trang fax")
    (out,), report = run("image.adjust", [src], {"brightness": 5}, tmp_path)  # was unreadable
    with Image.open(out) as im:
        assert im.tag_v2[270] == "Trang fax" and im.convert("L").getpixel((100, 80)) < 40
    assert report.ok, report


def test_moving_and_rare_pictures_to_pdf(tmp_path: Path) -> None:
    moving = tmp_path / "a.gif"
    first, *more = [Image.new("RGB", (60, 40), c) for c in ("red", "green", "blue")]
    first.save(moving, save_all=True, append_images=more)
    logo = tmp_path / "b.jp2"
    Image.new("RGB", (60, 40), "#7357ff").save(logo)
    (pdf,), report = run("image.to_pdf", [moving, logo], {}, tmp_path)
    assert report.ok and len(report.warnings) == 1 and "first picture" in report.warnings[0]
    with pymupdf.open(pdf) as doc:
        assert [p.get_pixmap().pixel(5, 5) for p in doc] == [(255, 0, 0), (115, 87, 255)]
