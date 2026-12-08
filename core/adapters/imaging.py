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
from PIL import Image, ImageOps

from core.config import get_settings
from core.errors import OperationFailed

pillow_heif.register_heif_opener()  # HEIC/HEIF read + write through Pillow

# extension -> Pillow format name
WRITE_FORMATS = {
    "png": "PNG", "jpg": "JPEG", "jpeg": "JPEG", "webp": "WEBP", "avif": "AVIF",
    "tiff": "TIFF", "bmp": "BMP", "gif": "GIF", "heic": "HEIF",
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
}
ORIENTATION = 274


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
        with Image.open(path) as im:
            if im.width * im.height > limit:
                raise OperationFailed("This image is too large to process.")
            fmt = im.format or ""
            frames = getattr(im, "n_frames", 1)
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
        with Image.open(path) as im:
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


def flatten(im: Image.Image, background: str = "#ffffff") -> Image.Image:
    """RGB version of `im`, compositing transparency over `background`."""
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        base = Image.new("RGBA", rgba.size, background)
        return Image.alpha_composite(base, rgba).convert("RGB")
    return im.convert("RGB")


def save(
    im: Image.Image, out: Path, ext: str, *, quality: int = 90, exif: Image.Exif | None = None,
    icc: bytes | None = None, background: str = "#ffffff", optimize: bool = True,
) -> None:  # fmt: skip
    """Write `im` as `ext`, adapting the colour mode to what the format can hold."""
    fmt = WRITE_FORMATS.get(ext)
    if fmt is None:
        raise OperationFailed(f"Cannot write .{ext} images.")
    kwargs: dict[str, Any] = {}
    if icc:
        kwargs["icc_profile"] = icc
    if exif is not None and len(exif) and fmt in ("JPEG", "WEBP", "PNG", "TIFF", "AVIF", "HEIF"):
        kwargs["exif"] = exif.tobytes()
    if fmt == "JPEG":
        im = flatten(im, background) if im.mode not in ("RGB", "L", "CMYK") else im
        kwargs.update(quality=quality, optimize=optimize)
    elif fmt in ("WEBP", "AVIF", "HEIF"):
        kwargs["quality"] = quality
        if im.mode not in ("RGB", "RGBA"):
            im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
    elif fmt == "PNG":
        kwargs["optimize"] = optimize
        if im.mode not in ("1", "L", "LA", "P", "RGB", "RGBA", "I;16"):
            im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
    elif fmt == "BMP":
        im = flatten(im, background) if "A" in im.getbands() else im.convert("RGB")
    elif fmt == "GIF":
        im = im.convert("RGBA" if "A" in im.getbands() else "RGB").convert(
            "P", palette=Image.Palette.ADAPTIVE
        )
    elif fmt == "TIFF":
        kwargs["compression"] = "tiff_lzw"
    try:
        im.save(out, fmt, **kwargs)
    except (OSError, ValueError, KeyError) as exc:
        raise OperationFailed(f"Could not write the image as .{ext}.") from exc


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
        with Image.open(io.BytesIO(source) if isinstance(source, bytes) else source) as im:
            if im.width * im.height > get_settings().max_image_pixels:
                raise OperationFailed("This image is too large to preview.")
            im.draft("RGB", (width * 2, width * 2))  # fast path for big JPEGs
            frame = ImageOps.exif_transpose(im.copy()) or im.copy()
    except OperationFailed:
        raise
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise OperationFailed("This file is not a readable image.") from exc
    frame.thumbnail((width, width * 4), Image.Resampling.LANCZOS)
    if frame.mode not in ("RGB", "RGBA", "L", "LA"):
        frame = frame.convert("RGBA" if "A" in frame.getbands() else "RGB")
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
