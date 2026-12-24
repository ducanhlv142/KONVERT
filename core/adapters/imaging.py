"""Raster image work through Pillow (+ pillow-heif for HEIC, OpenCV for document scans).

Plugins use these helpers instead of Pillow directly so the engine can be swapped.
"""

from __future__ import annotations

import io
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pillow_heif
from PIL import Image, ImageCms, ImageOps

from core.config import get_settings
from core.errors import OperationFailed

pillow_heif.register_heif_opener()  # HEIC/HEIF read + write through Pillow

# extension -> Pillow format name
WRITE_FORMATS = {
    "png": "PNG", "jpg": "JPEG", "jpeg": "JPEG", "webp": "WEBP", "avif": "AVIF",
    "tiff": "TIFF", "bmp": "BMP", "gif": "GIF", "heic": "HEIF",
    "ico": "ICO", "icns": "ICNS", "jp2": "JPEG2000", "tga": "TGA", "ppm": "PPM", "qoi": "QOI",
}  # fmt: skip
FORMAT_EXT = {
    "JPEG": "jpg",
    "PNG": "png",
    "WEBP": "webp",
    "AVIF": "avif",
    "TIFF": "tiff",
    "BMP": "bmp",
    "GIF": "gif",
    "HEIF": "heic",
    "MPO": "jpg",
    "JPEG2000": "jp2",
}
# The only readers used. Pillow has more, among them EPS, which would start Ghostscript.
READ_FORMATS = [
    *(f for f in FORMAT_EXT if f != "MPO"),
    "ICO",
    "ICNS",
    "TGA",
    "PSD",
    "PPM",
    "PCX",
    "QOI",
    "DDS",
]
_ONE_PICTURE = {"PSD", "ICO", "ICNS"}  # "frames" are layers or sizes of the same picture
_ICON_SIZES = [16, 24, 32, 48, 64, 128, 256]
ORIENTATION = 274
_DEEP = {"I;16", "I;16L", "I;16B", "I;16N", "I", "F"}  # greys with more than 8 bits
# TIFF tags that describe how the pixels are stored. They belong to the old file, not the new one.
_STORAGE_TAGS = {
    *range(254, 260), *range(262, 267), 273, *range(277, 282), 284, *range(288, 294), 301,
    *range(317, 329), 330, 332, 333, 334, *range(336, 348), *range(512, 522), *range(529, 533),
    34675,
}  # fmt: skip


@dataclass
class Loaded:
    image: Image.Image
    ext: str  # real format of the source
    exif: Image.Exif
    icc: bytes | None
    frames: int


def open_image(path: Path) -> Loaded:
    """Open an image safely: size-capped, orientation applied, friendly errors."""
    limit = get_settings().max_image_pixels
    try:
        with Image.open(path, formats=READ_FORMATS) as im:
            if im.width * im.height > limit:
                raise OperationFailed("This image is too large to process.")
            fmt = im.format or ""
            frames = 1 if fmt in _ONE_PICTURE else getattr(im, "n_frames", 1)
            exif = im.getexif()
            icc = im.info.get("icc_profile")
            im.load()
            upright = ImageOps.exif_transpose(im)  # copies; orientation tag removed
            if upright is None:
                upright = im.copy()
    except OperationFailed:
        raise
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise OperationFailed("This file is not a readable image.") from exc
    if ORIENTATION in exif:
        exif[ORIENTATION] = 1
    return Loaded(upright, FORMAT_EXT.get(fmt, fmt.lower()), exif, icc, frames)


def iter_frames(path: Path) -> list[Image.Image]:
    """All frames of a (multi-page) image, orientation applied, each fully loaded."""
    limit = get_settings().max_image_pixels
    out: list[Image.Image] = []
    try:
        with Image.open(path, formats=READ_FORMATS) as im:
            total = getattr(im, "n_frames", 1)
            if im.width * im.height * total > limit * 4:
                raise OperationFailed("This image is too large to process.")
            for i in range(total):
                im.seek(i)
                frame = ImageOps.exif_transpose(im.copy())
                out.append(frame if frame is not None else im.copy())
    except OperationFailed:
        raise
    except (OSError, ValueError, EOFError, SyntaxError, Image.DecompressionBombError) as exc:
        raise OperationFailed("This file is not a readable image.") from exc
    return out


def eight_bit(im: Image.Image) -> Image.Image:
    """Greys of 16 or 32 bits or with decimals as ordinary ones.

    Pillow's own conversion cuts off everything above 255, which turns a scan white."""
    if im.mode not in _DEEP:
        return im
    import numpy as np  # half a second that every thumbnail would wait for otherwise

    data = np.nan_to_num(np.asarray(im).astype(np.float32), nan=0, posinf=0, neginf=0)
    low, high = 0.0, 65535.0
    if im.mode in ("I", "F"):  # nothing says which value is white: take the usual ones, or stretch
        low, top = min(float(data.min()), 0.0), float(data.max())
        usual = (1.0, 255.0, 65535.0) if im.mode == "F" else (255.0, 65535.0)
        high = next((h for h in usual if top <= h and low == 0), top)
    data = (data - low) * (255 / max(high - low, 1e-9))
    out = Image.fromarray(np.rint(data).clip(0, 255).astype(np.uint8))
    out.info = {k: v for k, v in im.info.items() if k != "transparency"}
    return out


def _sixteen_bit(im: Image.Image) -> Image.Image:
    """32-bit greys for a format that has 16: exact if the values fit."""
    if im.mode == "I":
        import numpy as np

        data = np.asarray(im)
        if data.min() >= 0 and 255 < data.max() <= 65535:
            return Image.fromarray(data.astype(np.uint16))
    return eight_bit(im)


def visible(im: Image.Image) -> Image.Image:
    """What a screen shows: 8-bit RGB, or RGBA if any of it is transparent."""
    cmyk = im.mode == "CMYK"
    im = to_srgb(im, im.info.get("icc_profile")) if cmyk else eight_bit(im)
    out = im.convert("RGBA" if im.has_transparency_data else "RGB")
    if cmyk:
        out.info.pop("icc_profile", None)
    return out


def flatten(im: Image.Image, background: str = "#ffffff") -> Image.Image:
    """RGB version of `im`, compositing transparency over `background`."""
    im = visible(im)
    if im.mode == "RGB":
        return im
    return Image.alpha_composite(Image.new("RGBA", im.size, background), im).convert("RGB")


def _portable(exif: Image.Exif) -> Image.Exif:
    if not _STORAGE_TAGS & set(exif):
        return exif
    copy = Image.Exif()
    copy.load(exif.tobytes())
    for tag in _STORAGE_TAGS & set(copy):
        del copy[tag]
    return copy


def to_srgb(im: Image.Image, icc: bytes | None) -> Image.Image:
    """`im` in sRGB, for files that cannot carry the colour profile the numbers depend on."""
    if not icc or im.mode not in ("RGB", "RGBA", "CMYK"):
        return im
    try:
        source = ImageCms.ImageCmsProfile(io.BytesIO(icc))
        target = ImageCms.createProfile("sRGB")
        colours = im.convert("RGB") if im.mode == "RGBA" else im
        out = ImageCms.profileToProfile(colours, source, target, outputMode="RGB")
    except (ImageCms.PyCMSError, OSError, ValueError):
        return im
    if out is None:
        return im
    if im.mode == "RGBA":
        out.putalpha(im.getchannel("A"))
    return out


def square(im: Image.Image) -> Image.Image:
    """`im` centred on a transparent square: icons are square, and stretching would distort it."""
    side = max(im.size)
    out = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    out.paste(visible(im).convert("RGBA"), ((side - im.width) // 2, (side - im.height) // 2))
    return out


def _for_gif(im: Image.Image, background: str) -> Image.Image:
    """At most 256 colours; a pixel is either visible or not, so soft edges go on `background`."""
    if im.mode in ("1", "L", "P") and not isinstance(im.info.get("transparency"), bytes):
        return im  # as it is, with its own palette and transparent colour
    if not im.has_transparency_data:
        return visible(im).convert("P", palette=Image.Palette.ADAPTIVE)
    hidden = im.convert("RGBA").getchannel("A").point(lambda a: 255 if a < 128 else 0)
    out = flatten(im, background).convert("P", palette=Image.Palette.ADAPTIVE, colors=255)
    out.paste(255, mask=hidden)
    out.info["transparency"] = 255
    return out


def save(
    im: Image.Image, out: Path, ext: str, *, quality: int = 90, exif: Image.Exif | None = None,
    icc: bytes | None = None, background: str = "#ffffff", optimize: bool = True,
) -> None:  # fmt: skip
    """Write `im` as `ext`, adapting the colour mode to what the format can hold."""
    fmt = WRITE_FORMATS.get(ext)
    if fmt is None:
        raise OperationFailed(f"Cannot write .{ext} images.")
    kwargs: dict[str, Any] = {}
    if "transparency" in im.info and fmt not in ("PNG", "GIF") and im.mode != "I;16":
        im = im.convert("RGBA")  # one colour (or some of the palette) stands for transparent
    if im.mode in _DEEP and fmt not in ("PNG", "JPEG2000", "TIFF"):
        im = eight_bit(im)
    elif im.mode in ("I", "F") and fmt != "TIFF":
        im = _sixteen_bit(im)
    no_profile = fmt in ("BMP", "GIF", "ICO", "ICNS", "JPEG2000", "TGA", "PPM", "QOI")
    if no_profile or (im.mode == "CMYK" and fmt not in ("JPEG", "TIFF")):
        im, icc = to_srgb(im, icc), None
    if icc:
        kwargs["icc_profile"] = icc
    exif = _portable(exif) if exif is not None else None
    if exif is not None and len(exif) and fmt in ("JPEG", "WEBP", "PNG", "TIFF", "AVIF", "HEIF"):
        kwargs["exif"] = exif.tobytes()
    if fmt == "JPEG":
        im = flatten(im, background) if im.mode not in ("RGB", "L", "CMYK") else im
        kwargs.update(quality=quality, optimize=optimize)
    elif fmt in ("WEBP", "AVIF", "HEIF"):
        kwargs["quality"] = quality
        im = im if im.mode in ("RGB", "RGBA") else visible(im)
    elif fmt == "PNG":
        kwargs["optimize"] = optimize
        if im.mode not in ("1", "L", "LA", "P", "RGB", "RGBA", "I;16"):
            im = visible(im)
    elif fmt == "BMP":
        im = flatten(im, background)
    elif fmt == "GIF":
        im = _for_gif(im, background)
    elif fmt == "TIFF":
        kwargs["compression"] = "tiff_lzw"
    elif fmt == "ICO":
        im = square(im)
        sizes = [s for s in _ICON_SIZES if s <= im.width] or [im.width]
        kwargs["sizes"] = [(s, s) for s in sizes]
    elif fmt == "ICNS":
        im = square(im)
    elif fmt == "JPEG2000":  # lossless unless told otherwise
        if im.mode not in ("L", "LA", "RGB", "RGBA", "I;16"):
            im = visible(im)
    elif fmt == "TGA":
        if im.mode not in ("L", "RGB", "RGBA"):
            im = visible(im)
        kwargs["compression"] = "tga_rle"
    elif fmt == "PPM":
        im = flatten(im, background)
    elif fmt == "QOI" and im.mode not in ("RGB", "RGBA"):
        im = visible(im)
    try:
        im.save(out, fmt, **kwargs)
    except (OSError, ValueError, KeyError) as exc:
        raise OperationFailed(f"Could not write the image as .{ext}.") from exc


def save_animation(frames: list[Image.Image], out: Path, ext: str, quality: int) -> None:
    """Moving picture as GIF, WebP, PNG (APNG) or AVIF, with the timing of the original frames."""
    durations = [int(f.info.get("duration") or 100) for f in frames]
    alpha = any(f.has_transparency_data for f in frames)
    ready = [visible(f).convert("RGBA" if alpha else "RGB") for f in frames]
    kwargs: dict[str, Any] = {"duration": durations, "loop": int(frames[0].info.get("loop", 0))}
    if ext == "gif":
        kwargs["disposal"] = 2 if alpha else 0
    elif ext == "png":
        kwargs.update(disposal=0, blend=0)  # every frame is complete and replaces the last
    else:
        kwargs["quality"] = quality
    try:
        ready[0].save(out, WRITE_FORMATS[ext], save_all=True, append_images=ready[1:], **kwargs)
    except (OSError, ValueError) as exc:
        raise OperationFailed(f"Could not write the animation as .{ext}.") from exc


def strip_jpeg_metadata(data: bytes, keep_orientation: int | None) -> bytes:
    """Remove EXIF/XMP/IPTC/comments from a JPEG without re-encoding (pixels stay identical).

    ICC profiles, JFIF and Adobe colour markers stay. If the picture relies on an EXIF
    orientation tag, a minimal EXIF block holding only that tag is kept, so it is not shown sideways.
    """
    if data[:2] != b"\xff\xd8":
        raise OperationFailed("This file is not a valid JPEG.")
    segments: list[bytes] = []
    pos = 2
    while pos + 4 <= len(data) and data[pos] == 0xFF:
        marker = data[pos + 1]
        if marker == 0xDA:  # start of scan: everything after is entropy-coded image data
            break
        if marker in (0x01, 0xFF) or 0xD0 <= marker <= 0xD7:
            pos += 2
            continue
        (length,) = struct.unpack(">H", data[pos + 2 : pos + 4])
        segments.append(data[pos : pos + 2 + length])
        pos += 2 + length
    DROP = {0xE1, 0xEC, 0xED, 0xFE}  # APP1 (EXIF/XMP), APP12, APP13 (IPTC), comments
    kept = [seg for seg in segments if seg[1] not in DROP]
    out = bytearray(b"\xff\xd8")
    if kept and kept[0][1] == 0xE0:  # JFIF must stay first
        out += kept.pop(0)
    if keep_orientation not in (None, 1):
        out += _orientation_only_exif(keep_orientation or 1)
    for seg in kept:
        out += seg
    out += data[pos:]
    return bytes(out)


def _orientation_only_exif(orientation: int) -> bytes:
    exif = Image.Exif()
    exif[ORIENTATION] = orientation
    payload = exif.tobytes()  # already starts with b"Exif\x00\x00"
    return b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload


def image_to_png_bytes(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def thumbnail_png(source: Path | bytes, width: int) -> bytes:
    """PNG no wider than `width` (orientation applied, first frame only)."""
    try:
        with Image.open(
            io.BytesIO(source) if isinstance(source, bytes) else source, formats=READ_FORMATS
        ) as im:
            if im.width * im.height > get_settings().max_image_pixels:
                raise OperationFailed("This image is too large to preview.")
            im.draft("RGB", (width * 2, width * 2))  # fast path for big JPEGs
            frame = ImageOps.exif_transpose(im.copy()) or im.copy()
    except OperationFailed:
        raise
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise OperationFailed("This file is not a readable image.") from exc
    if frame.mode not in ("RGB", "RGBA", "L", "LA"):
        frame = visible(frame)
    frame.thumbnail((width, width * 4), Image.Resampling.LANCZOS)
    return image_to_png_bytes(frame)


# --- OCR support -----------------------------------------------------------------------------------
def rotate_file(path: Path, clockwise: int) -> None:
    """Rotate an image file in place by a multiple of 90 degrees (exact, no resampling)."""
    if clockwise % 360 == 0:
        return
    with Image.open(path) as im:
        im.load()
        turned = im.rotate(-clockwise, expand=True)
    turned.save(path)


def frames_for_ocr(path: Path, work_dir: Path, default_dpi: int = 300) -> list[tuple[Path, int]]:
    """Every frame of an image as an upright greyscale PNG, with the resolution to tell the OCR.

    Images without a plausible resolution (missing, or the 72 dpi cameras write) get `default_dpi`.
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    frames = iter_frames(path)  # validates the file and the pixel cap
    with Image.open(path) as probe:
        dpi_info = probe.info.get("dpi", (0, 0))
    try:
        dpi = int(round(float(dpi_info[0])))
    except (TypeError, ValueError, IndexError):
        dpi = 0
    if dpi < 100:
        dpi = default_dpi
    out: list[tuple[Path, int]] = []
    for n, frame in enumerate(frames):
        target = work_dir / f"frame{n:04d}.png"
        flatten(frame).convert("L").save(target, dpi=(dpi, dpi))
        out.append((target, dpi))
    return out
