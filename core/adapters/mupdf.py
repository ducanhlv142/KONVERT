"""Rendering, text, stamping and image→PDF through PyMuPDF (AGPL: see docs/LICENSES.md).

Everything the rest of KONVERT needs from PyMuPDF goes through this module, so the engine can be
replaced (e.g. pypdfium2 + pikepdf) without touching plugins.
"""

from __future__ import annotations

import contextlib
import re
import secrets
import shutil
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image, ImageOps

from core.adapters import imaging
from core.config import get_settings
from core.errors import OperationFailed

pymupdf.TOOLS.mupdf_display_errors(False)

_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "C:/Windows/Fonts/arial.ttf",
)
PAGE_SIZES = {"a4": (595.28, 841.89), "letter": (612.0, 792.0)}


def open_doc(path: Path) -> Any:
    """Open a PDF for rendering/stamping; refuses damaged, encrypted and oversized files."""
    try:
        doc = pymupdf.open(path)
    except Exception as exc:
        raise OperationFailed("This file is not a valid PDF or is damaged.") from exc
    if doc.needs_pass:
        doc.close()
        raise OperationFailed("This PDF is password-protected. Unlock it first.")
    if doc.page_count > get_settings().max_pages:
        doc.close()
        raise OperationFailed(f"Too many pages (limit {get_settings().max_pages}).")
    return doc


def find_font() -> Path | None:
    configured = get_settings().font_path
    for candidate in (configured, *_FONT_CANDIDATES):
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    return None


def require_font(text: str) -> Path | None:
    """A Unicode font for `text`. Plain Latin-1 text can fall back to a built-in font."""
    font = find_font()
    if font is None and not text.isascii():
        raise OperationFailed(
            "No Unicode font is installed on this server, so this text cannot be drawn. "
            "Install a font such as DejaVu Sans or set KONVERT_FONT_PATH."
        )
    return font


# --- rendering ----------------------------------------------------------------------------------
def render_page_png(path: Path, index: int, width: int) -> bytes:
    doc = open_doc(path)
    try:
        if not 0 <= index < doc.page_count:
            raise OperationFailed("Page not found.")
        page = doc[index]
        zoom = width / max(page.rect.width, 1)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        return bytes(pix.tobytes("png"))
    finally:
        doc.close()


def pdf_to_images(
    path: Path, out_dir: Path, stem: str, indexes: list[int], fmt: str, dpi: int
) -> list[Path]:
    doc = open_doc(path)
    outputs: list[Path] = []
    try:
        for index in indexes:
            page = doc[index]
            if fmt == "svg":  # letters become shapes, so the look does not depend on fonts
                target = out_dir / f"{stem}_p{index + 1:03d}.svg"
                target.write_text(page.get_svg_image(text_as_path=True), encoding="utf-8")
                outputs.append(target)
                continue
            pixels = page.rect.width * page.rect.height * (dpi / 72) ** 2
            if pixels > get_settings().max_image_pixels:
                raise OperationFailed(
                    "A page is too large to render at this resolution. Lower the DPI."
                )
            pix = page.get_pixmap(dpi=dpi, alpha=False)
            target = out_dir / f"{stem}_p{index + 1:03d}.{fmt}"
            if fmt == "jpg":
                pix.save(target, jpg_quality=92)
            elif fmt == "png":
                pix.save(target)
            else:
                picture = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                options = {"compression": "tiff_lzw"} if fmt == "tiff" else {"quality": 90}
                picture.save(target, dpi=(dpi, dpi), **options)
            outputs.append(target)
    finally:
        doc.close()
    return outputs


def extract_text(path: Path, max_pages: int = 5) -> str:
    """NFC-normalised text of the first pages, whitespace collapsed (used by fidelity checks)."""
    doc = open_doc(path)
    try:
        parts = [doc[i].get_text() for i in range(min(max_pages, doc.page_count))]
    finally:
        doc.close()
    return " ".join(unicodedata.normalize("NFC", " ".join(parts)).split())


def unembedded_fonts(path: Path) -> list[str]:
    """Names of fonts used in the file whose programs are not stored in it."""
    doc = open_doc(path)
    try:
        names: dict[str, None] = {}
        for page in doc:
            for font in page.get_fonts():
                if font[1] == "n/a":  # no embedded font file
                    names[str(font[3]).split("+")[-1]] = None
    finally:
        doc.close()
    return list(names)


def all_text(path: Path) -> str:
    """NFC-normalised text of every page, whitespace collapsed."""
    return extract_text(path, max_pages=get_settings().max_pages)


def toc_level1(path: Path) -> list[tuple[str, int]]:
    """Top-level bookmarks as (title, zero-based page)."""
    doc = open_doc(path)
    try:
        return [(t, p - 1) for lvl, t, p in doc.get_toc(simple=True) if lvl == 1 and p >= 1]
    finally:
        doc.close()


# --- stamping -------------------------------------------------------------------------------------
def _parse_color(value: str) -> tuple[float, float, float]:
    v = value.lstrip("#")
    if len(v) != 6:
        raise OperationFailed("Colour must look like #RRGGBB.")
    try:
        r, g, b = (int(v[i : i + 2], 16) / 255 for i in (0, 2, 4))
    except ValueError as exc:
        raise OperationFailed("Colour must look like #RRGGBB.") from exc
    return r, g, b


@dataclass
class TextStyle:
    size: float = 48
    color: str = "#888888"
    opacity: float = 0.3
    angle: float = 0


def _fontname(font: Path | None) -> str:
    """Unique per call: reusing a name would silently pick up an earlier, already-subset font
    from the same PDF (e.g. one made by a previous page-number run) and lose glyphs."""
    return f"kv{secrets.token_hex(4)}" if font else "helv"


def _draw_text(
    page: Any,
    text: str,
    centre: Any,
    style: TextStyle,
    font: Path | None,
    visual_angle: float,
    fontname: str,
) -> None:
    """Draw `text` centred on `centre` (visual page coordinates), upright for the viewer."""
    fontfile = str(font) if font else None
    measure = pymupdf.Font(fontfile=fontfile) if font else pymupdf.Font("helv")
    width = measure.text_length(text, fontsize=style.size)
    point = pymupdf.Point(centre) * page.derotation_matrix
    origin = pymupdf.Point(point.x - width / 2, point.y + style.size * 0.3)
    # Visual angle is counter-clockwise; the page's /Rotate turns content clockwise.
    morph = (point, pymupdf.Matrix(visual_angle + page.rotation))
    page.insert_text(
        origin, text, fontsize=style.size, fontname=fontname, fontfile=fontfile,
        color=_parse_color(style.color), fill_opacity=style.opacity, stroke_opacity=style.opacity,
        morph=morph, overlay=True,
    )  # fmt: skip


def watermark_text(
    src: Path, out: Path, text: str, style: TextStyle, indexes: list[int], tile: bool
) -> None:
    font = require_font(text)
    fontname = _fontname(font)
    doc = open_doc(src)
    try:
        for index in indexes:
            page = doc[index]
            vis = page.rect  # already the rotated (visual) rectangle
            if tile:
                step_x, step_y = max(style.size * len(text) * 0.8, 120), max(style.size * 3, 120)
                y = step_y / 2
                while y < vis.height:
                    x = step_x / 2
                    while x < vis.width:
                        _draw_text(
                            page, text, pymupdf.Point(x, y), style, font, style.angle, fontname
                        )
                        x += step_x
                    y += step_y
            else:
                _draw_text(
                    page,
                    text,
                    pymupdf.Point(vis.width / 2, vis.height / 2),
                    style,
                    font,
                    style.angle,
                    fontname,
                )
        _save(doc, out)
    finally:
        doc.close()


def number_pages(
    src: Path, out: Path, template: str, position: str, start: int, size: float, margin: float,
    color: str, indexes: list[int],
) -> None:  # fmt: skip
    font = require_font(template)
    fontname = _fontname(font)
    doc = open_doc(src)
    total = doc.page_count
    try:
        for counter, index in enumerate(indexes):
            page = doc[index]
            text = template.replace("{n}", str(start + counter)).replace("{total}", str(total))
            vis = page.rect  # visual size, already accounts for /Rotate
            vert, _, horiz = position.partition("-")
            y = margin + size / 2 if vert == "top" else vis.height - margin - size / 2
            measure = pymupdf.Font(fontfile=str(font)) if font else pymupdf.Font("helv")
            half = measure.text_length(text, fontsize=size) / 2
            x = {
                "left": margin + half,
                "center": vis.width / 2,
                "right": vis.width - margin - half,
            }[horiz]
            _draw_text(
                page, text, pymupdf.Point(x, y), TextStyle(size, color, 1.0, 0), font, 0, fontname
            )
        _save(doc, out)
    finally:
        doc.close()


def stamp_image(
    src: Path,
    image: Path,
    out: Path,
    x_pct: float,
    y_pct: float,
    width_pct: float,
    indexes: list[int],
) -> None:
    """Place an image (e.g. a signature) without resampling it: JPEG/PNG bytes are embedded as-is."""
    prepared = image
    with Image.open(image) as im:
        ratio = im.height / im.width
        if im.format not in ("JPEG", "PNG"):
            prepared = out.parent / ".work" / "stamp.png"
            prepared.parent.mkdir(parents=True, exist_ok=True)
            imaging.visible(im).convert("RGBA").save(prepared)
    doc = open_doc(src)
    try:
        for index in indexes:
            page = doc[index]
            vis = page.rect  # visual size, already accounts for /Rotate
            w = vis.width * width_pct / 100
            h = w * ratio
            cx, cy = vis.width * x_pct / 100, vis.height * y_pct / 100
            visual = pymupdf.Rect(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
            with _unrotated(page) as angle:
                rect = _visual_to_page(visual, angle, page.rect.width, page.rect.height)
                page.insert_image(rect, filename=str(prepared), rotate=angle, overlay=True)
        _save(doc, out)
    finally:
        doc.close()


@contextmanager
def _unrotated(page: Any) -> Iterator[int]:
    """Work on the page with /Rotate cleared, then restore it. Yields the original angle.

    Mapping through `derotation_matrix` is wrong when a rotated page also has an offset CropBox
    (the result is shifted by the offset), so we do not rely on it."""
    angle = page.rotation
    page.set_rotation(0)
    try:
        yield angle
    finally:
        page.set_rotation(angle)


def _visual_to_page(rect: Any, angle: int, width: float, height: float) -> Any:
    """Map a rectangle as the reader sees it to the coordinates of the unrotated page, whose
    visible area is `width` x `height`."""

    def point(x: float, y: float) -> tuple[float, float]:
        return {
            0: (x, y),
            90: (y, height - x),
            180: (width - x, height - y),
            270: (width - y, x),
        }[angle]

    return pymupdf.Rect(point(rect.x0, rect.y0), point(rect.x1, rect.y1)).normalize()


def _save(doc: Any, out: Path) -> None:
    with contextlib.suppress(Exception):  # optional optimisation
        doc.subset_fonts()  # keeps the embedded Unicode font small
    doc.save(out, garbage=3, deflate=True)


_POINTS = {"": 0.75, "px": 0.75, "pt": 1.0, "pc": 12.0, "in": 72.0, "cm": 72 / 2.54, "mm": 72 / 25.4,
           "q": 72 / 101.6, "em": 12.0, "rem": 12.0, "ex": 6.0}  # fmt: skip


def _open_svg(path: Path) -> Any:
    """An SVG whose page has its real size in points.

    MuPDF takes one pixel (1/96 inch) for a point, and a size in percent for a Letter page.
    External resources are never fetched, so a hostile SVG cannot phone home."""
    from lxml import etree

    try:
        data = path.read_bytes()
        parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
        try:
            root = etree.fromstring(data, parser)
        except etree.XMLSyntaxError:  # MuPDF is more patient
            return pymupdf.open("svg", data)
        box = [float(v) for v in re.findall(r"[-+.\deE]+", root.get("viewBox", ""))][:4]
        given = [
            re.fullmatch(r"\s*([\d.]+(?:[eE][-+]?\d+)?)\s*([a-zA-Z]*)\s*", root.get(side, ""))
            for side in ("width", "height")
        ]
        size = [float(m[1]) * _POINTS.get(m[2].lower(), 0.75) if m else 0.0 for m in given]
        if len(box) == 4 and box[2] > 0 and box[3] > 0:
            if not any(size):
                size = [box[2] * 0.75, box[3] * 0.75]
            size[0] = size[0] or size[1] * box[2] / box[3]
            size[1] = size[1] or size[0] * box[3] / box[2]
        elif all(size):
            root.set("viewBox", f"0 0 {size[0] / 0.75:g} {size[1] / 0.75:g}")
        if all(size):
            root.set("width", f"{size[0]:g}")
            root.set("height", f"{size[1]:g}")
        return pymupdf.open("svg", etree.tostring(root))
    except OperationFailed:
        raise
    except Exception as exc:
        raise OperationFailed("This file is not a valid SVG image.") from exc


def vector_to_pdf(path: Path, kind: str, out: Path) -> None:
    """SVG or XPS as PDF; lines and letters stay lines and letters."""
    if kind == "svg":
        doc = _open_svg(path)
    else:
        try:
            doc = pymupdf.open(path, filetype=kind)
        except Exception as exc:
            raise OperationFailed("This file is damaged.") from exc
    with doc:
        if doc.page_count == 0:
            raise OperationFailed("This file has no pages.")
        out.write_bytes(doc.convert_to_pdf())


def content_box(page: Any) -> Any | None:
    """The part of a page with something on it, or None. LibreOffice paints the paper first."""
    whole, area = pymupdf.Rect(), page.rect.get_area()
    for number, entry in enumerate(page.get_bboxlog()):
        box = pymupdf.Rect(entry[1]) & page.rect
        paper = number == 0 and entry[0] == "fill-path" and box.get_area() > 0.99 * area
        if not paper and (box.width > 0 or box.height > 0):
            whole = pymupdf.Rect(
                min(whole.x0, box.x0), min(whole.y0, box.y0),
                max(whole.x1, box.x1), max(whole.y1, box.y1),
            ) if whole.x1 > whole.x0 or whole.y1 > whole.y0 else box  # fmt: skip
    return whole if whole.width > 0 or whole.height > 0 else None


def crop_to_content(path: Path, margin: float = 2.0) -> None:
    """Cut the empty paper around the drawing on every page."""
    data = path.read_bytes()
    with pymupdf.open("pdf", data) as doc:
        for page in doc:
            box = content_box(page)
            if box is not None:
                page.set_cropbox((box + (-margin, -margin, margin, margin)) & page.rect)
        path.write_bytes(doc.tobytes(garbage=3, deflate=True))


def render_svg_png(path: Path, dpi: int) -> bytes:
    """Rasterise an SVG."""
    doc = _open_svg(path)
    try:
        page = doc[0]
        scale = dpi / 72
        if page.rect.width * page.rect.height * scale**2 > get_settings().max_image_pixels:
            raise OperationFailed("This SVG is too large to render at this resolution.")
        return bytes(
            page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=True).tobytes("png")
        )
    finally:
        doc.close()


# --- compression ---------------------------------------------------------------------------------
LOSSY_PRESETS = {
    "low": (200, 85),
    "medium": (150, 70),
    "high": (100, 50),
}  # (target dpi, JPEG quality)


def compress_images(src: Path, out: Path, level: str) -> None:
    """Downsample and re-encode raster images only. Text, fonts and vector art are not touched,
    so searchable Vietnamese text survives (Ghostscript's pdfwrite did not preserve it)."""
    dpi, quality = LOSSY_PRESETS[level]
    doc = open_doc(src)
    try:
        doc.rewrite_images(dpi_threshold=int(dpi * 1.25), dpi_target=dpi, quality=quality)
        doc.save(out, garbage=4, deflate=True, use_objstms=1)
    finally:
        doc.close()


# --- images → PDF -------------------------------------------------------------------------------
def expand_frames(images: list[Path], work_dir: Path) -> list[Path]:
    """One file per page: multi-page TIFFs are split into PNG frames, everything else passes through."""
    work_dir.mkdir(parents=True, exist_ok=True)
    out: list[Path] = []
    for n, path in enumerate(images):
        try:
            with Image.open(path) as im:
                frames = getattr(im, "n_frames", 1)
                is_tiff = im.format == "TIFF"
        except Exception as exc:
            raise OperationFailed("One of the files is not a readable image.") from exc
        if frames > 1 and is_tiff:
            for i, frame in enumerate(imaging.iter_frames(path)):
                target = work_dir / f"tiff{n}_{i:04d}.png"
                imaging.visible(frame).save(target)
                out.append(target)
        else:
            out.append(path)
    return out


def images_to_pdf(
    images: list[Path],
    out: Path,
    page_size: str,
    margin_mm: float,
    work_dir: Path,
    default_dpi: float = 72,
) -> int:
    """Write one page per image (or per TIFF frame). Returns the page count.

    `default_dpi` sizes "fit" pages of images that carry no resolution (photos, screenshots). When it
    is above 72 it also replaces values below 100, which cameras write by default and which would
    otherwise make a photo a metre-wide page."""
    work_dir.mkdir(parents=True, exist_ok=True)
    images = expand_frames(images, work_dir)
    doc = pymupdf.open()
    margin = margin_mm * 72 / 25.4
    max_px = get_settings().max_image_pixels
    for n, path in enumerate(images):
        try:
            with Image.open(path) as im:
                if im.width * im.height > max_px:
                    raise OperationFailed("An image is too large to convert.")
                fmt, dpi = im.format, im.info.get("dpi", (default_dpi,))[0] or default_dpi
                if default_dpi > 72 and float(dpi) < 100:
                    dpi = default_dpi
                needs_rewrite = fmt not in ("JPEG", "PNG") or (im.getexif().get(274, 1) != 1)
                if needs_rewrite:
                    fixed = ImageOps.exif_transpose(im)
                    path = work_dir / f"img{n}.png"
                    imaging.visible(fixed).save(path)
                    w, h = fixed.size
                else:
                    w, h = im.size
        except OperationFailed:
            raise
        except Exception as exc:
            raise OperationFailed("One of the files is not a readable image.") from exc
        if page_size == "fit":
            scale = 72 / min(max(float(dpi), 36), 1200)
            pw, ph = w * scale + 2 * margin, h * scale + 2 * margin
        else:
            pw, ph = PAGE_SIZES[page_size]
            if w > h:
                pw, ph = ph, pw
        page = doc.new_page(width=pw, height=ph)
        page.insert_image(
            pymupdf.Rect(margin, margin, pw - margin, ph - margin),
            filename=str(path),
            keep_proportion=True,
        )
    count = int(doc.page_count)
    _save(doc, out)
    doc.close()
    shutil.rmtree(work_dir, ignore_errors=True)
    return count


# --- OCR support -----------------------------------------------------------------------------------
# The OCR plugin renders pages here, lets Tesseract produce a text-only PDF per page, and lays that
# invisible text over the ORIGINAL page. The page's images and vector content are never re-encoded.
def page_text_kind(page: Any) -> str:
    """Kind of text on a page: none, invisible (render mode 3, e.g. an old OCR layer) or visible."""
    visible = invisible = False
    for span in page.get_texttrace():
        if not any(ch[0] > 32 for ch in span.get("chars", ())):
            continue
        if span.get("type") == 3 or span.get("opacity", 1) == 0:
            invisible = True
        else:
            visible = True
            break
    return "visible" if visible else "invisible" if invisible else "none"


def looks_like_stamped_scan(page: Any, max_chars: int = 200) -> bool:
    """A large raster image with only a little real text, e.g. a scan carrying a digital-signature
    stamp or a page number. Such a page is probably mostly unsearchable."""
    chars = sum(1 for ch in page.get_text() if not ch.isspace())
    return chars < max_chars and native_dpi(page) is not None


MIN_SCAN_DPI = 140
MIN_SCAN_PIXELS = 1200  # short side; A4 at 150 dpi has 1240


def native_dpi(page: Any) -> float | None:
    """Resolution of the main raster image on the page (a scan), or None if there is none."""
    page_area = max(page.rect.width * page.rect.height, 1)
    best: float | None = None
    for info in page.get_image_info():
        box = pymupdf.Rect(info["bbox"])
        area = box.width * box.height
        if area < 0.2 * page_area or not info.get("width") or not info.get("height"):
            continue
        dpi = ((info["width"] * info["height"]) / area) ** 0.5 * 72
        best = dpi if best is None else max(best, dpi)
    return best


def low_resolution_scan(page: Any) -> float | None:
    """DPI of the page's scan if it is too coarse to read reliably, else None. A low DPI alone is
    not enough: photos are often tagged 72 dpi although they have plenty of pixels."""
    dpi = native_dpi(page)
    if dpi is None or dpi >= MIN_SCAN_DPI:
        return None
    short_side = min(page.rect.width, page.rect.height) / 72 * dpi
    return dpi if short_side < MIN_SCAN_PIXELS else None


def render_for_ocr(page: Any, dpi: int, target: Path) -> int:
    """Render the page as seen by a reader (rotation applied) in greyscale. Returns the dpi used,
    lowered if needed to respect the pixel cap."""
    cap = get_settings().max_image_pixels
    area_in = max(page.rect.width * page.rect.height / 72**2, 1e-6)
    dpi = int(min(dpi, (cap / area_in) ** 0.5))
    if dpi < 72:
        raise OperationFailed("A page is too large to OCR.")
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
    pix.set_dpi(dpi, dpi)
    pix.save(target)
    return dpi


def set_rotation(page: Any, degrees: int) -> None:
    page.set_rotation(degrees % 360)


def strip_text(page: Any) -> None:
    """Remove all text of a page, keeping images and drawings (used to redo an old OCR layer)."""
    with _unrotated(page):
        page.add_redact_annot(page.rect, fill=False)
        page.apply_redactions(
            images=pymupdf.PDF_REDACT_IMAGE_NONE,  # type: ignore[attr-defined]
            graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,  # type: ignore[attr-defined]
            text=pymupdf.PDF_REDACT_TEXT_REMOVE,  # type: ignore[attr-defined]
        )


def add_text_layer(page: Any, layer_pdf: Path) -> None:
    """Lay Tesseract's text-only page over `page`, stretched to the visible page rectangle."""
    with pymupdf.open(layer_pdf) as layer:
        if layer.page_count < 1:
            raise OperationFailed("OCR did not produce a text layer for a page.")
        with _unrotated(page) as angle:
            # show_pdf_page turns counter-clockwise, /Rotate clockwise: the same angle cancels out.
            page.show_pdf_page(
                page.rect, layer, 0, keep_proportion=False, overlay=True, rotate=angle
            )


def new_pdf() -> Any:
    return pymupdf.open()


def save_pdf(doc: Any, out: Path) -> None:
    doc.save(out, garbage=3, deflate=True)


def page_texts(path: Path, indexes: list[int]) -> list[str]:
    """NFC text of the given pages (used to verify an OCR text layer can be extracted)."""
    with open_doc(path) as doc:
        return [unicodedata.normalize("NFC", doc[i].get_text()) for i in indexes]


def place_centre(
    pdf: bytes, *, paper: tuple[float, float], centre: tuple[float, float], scale: float
) -> bytes:
    """New one-page PDF of size `paper` (points): page 1 of `pdf`, scaled by `scale` and moved so
    that its point `centre` lands in the middle. Stays vector."""
    source = pymupdf.open("pdf", pdf)
    out = pymupdf.open()
    page = out.new_page(width=paper[0], height=paper[1])
    x0 = paper[0] / 2 - centre[0] * scale
    y0 = paper[1] / 2 - centre[1] * scale
    size = source[0].rect
    target = pymupdf.Rect(x0, y0, x0 + size.width * scale, y0 + size.height * scale)
    page.show_pdf_page(target, source, 0)
    return bytes(out.tobytes(garbage=3, deflate=True))


def first_page_size(pdf: bytes) -> tuple[float, float]:
    rect = pymupdf.open("pdf", pdf)[0].rect
    return rect.width, rect.height


def first_page_png(pdf: bytes, target: Path, dpi: int) -> None:
    pix = pymupdf.open("pdf", pdf)[0].get_pixmap(dpi=dpi, alpha=False)
    pix.set_dpi(dpi, dpi)
    pix.save(target)


def first_page_svg(pdf: bytes) -> str:
    return str(pymupdf.open("pdf", pdf)[0].get_svg_image(text_as_path=True))
