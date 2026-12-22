"""DXF model space -> one vector PDF page at a known scale; PNG and SVG are made from that page.

ezdxf truncates the page size to whole points and derives the drawing scale from the truncated
number (about 0.1 % short on A4), so `_exact_page` puts the vector page back on paper of the exact
size. tests/test_cad.py measures the result.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ezdxf import recover
from ezdxf.addons.drawing import config, layout
from ezdxf.addons.drawing import pymupdf as ezpdf
from ezdxf.addons.drawing.frontend import Frontend
from ezdxf.addons.drawing.pipeline import prepare_string_for_rendering
from ezdxf.addons.drawing.properties import RenderContext
from ezdxf.filemanagement import readfile
from ezdxf.lldxf.const import DXFError

from core.adapters import mupdf
from core.errors import OperationFailed, ValidationFailed
from plugins.cad import legacy_vn

MM_TO_PT = 72.0 / 25.4
MARGIN_MM = 10.0
MAX_PAGE_MM = 5000.0  # PDF viewers stop at 14400 pt (5080 mm)
PAPERS = {"A4": (210, 297), "A3": (297, 420), "A2": (420, 594), "A1": (594, 841), "A0": (841, 1189)}
UNIT_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "inch": 25.4, "feet": 304.8}
_INSUNITS = {1: "inch", 2: "feet", 4: "mm", 5: "cm", 6: "m"}


@dataclass
class Rendered:
    pdf: bytes
    paper_mm: tuple[float, float]
    content_mm: tuple[float, float]
    units: str | None
    mm_per_unit: float  # millimetres on paper per drawing unit
    warnings: list[str] = field(default_factory=list)


class _Frontend(Frontend):
    """Remembers what could not be drawn instead of only logging it."""

    skipped: Counter[str]

    def skip_entity(self, entity: Any, msg: str) -> None:
        if msg != "invisible":  # hidden on purpose by the author
            self.skipped[entity.dxftype()] += 1


def _watch_glyphs(frontend: Any) -> set[str]:
    """Collect the characters that the font used for them cannot draw (they become boxes)."""
    pipeline = frontend.pipeline
    draw_text = pipeline.draw_text
    missing: set[str] = set()

    def checked(text: str, transform: Any, properties: Any, cap_height: float,
                dxftype: str = "TEXT") -> None:  # fmt: skip
        face = properties.font or pipeline.default_font_face
        cmap = getattr(pipeline.text_engine.get_font(face).glyph_cache, "cmap", None)
        if cmap:
            shown = prepare_string_for_rendering(text, dxftype)
            missing.update(c for c in shown if not c.isspace() and ord(c) not in cmap)
        draw_text(text, transform, properties, cap_height, dxftype)

    pipeline.draw_text = checked
    return missing


def load(path: Path) -> Any:
    try:
        with path.open("rb") as fh:
            binary = fh.read(22) == b"AutoCAD Binary DXF\r\n\x1a\x00"
        doc = readfile(path) if binary else recover.readfile(path)[0]
    except (OSError, DXFError, ValueError, UnicodeError) as exc:
        raise OperationFailed("This DXF file is damaged or not supported.") from exc
    return doc


def _legacy_warnings(doc: Any, done: legacy_vn.Conversion | None) -> list[str]:
    """What the reader must know about TCVN3 / VNI text (`done` is None when conversion is off)."""
    if done is None:
        if any(legacy_vn.font_kind(s.dxf.font or "") for s in doc.styles):
            return [
                "The drawing uses TCVN3 or VNI Vietnamese fonts and conversion is off, so its "
                "Vietnamese text is probably unreadable in the result."
            ]
        return []
    out: list[str] = []
    if done.converted:
        note = (
            f"Converted {done.converted} text(s) from TCVN3 or VNI fonts to Unicode; "
            "check the Vietnamese text against the original."
        )
        if done.capitals_by_name:
            note += " Capital letters were read from font names ending in H."
        out.append(note)
    if done.kept:
        out.append(
            f"{done.kept} text(s) in TCVN3 or VNI fonts could not be converted and are drawn "
            "as stored."
        )
    return out


def _document_warnings(doc: Any, done: legacy_vn.Conversion | None) -> list[str]:
    warnings = _legacy_warnings(doc, done)
    fonts = [(s.dxf.font or "").lower() for s in doc.styles]
    if any(f.endswith(".shx") or f == "txt" for f in fonts):
        warnings.append("AutoCAD SHX fonts were replaced, so text widths can differ.")
    if any(b.block is not None and b.block.dxf.flags & 4 for b in doc.blocks):
        warnings.append("External references (xrefs) are not included.")
    if any(len(space) for space in doc.layouts if space.name != "Model"):
        warnings.append("Only model space is drawn; paper space layouts are ignored.")
    return warnings


def render(
    path: Path,
    *,
    paper: str,
    scale: str,
    units: str = "auto",
    monochrome: bool = False,
    convert_legacy_vietnamese: bool = True,
) -> Rendered:
    """`scale` is "fit" or "1:N"; `paper` is a key of PAPERS or "auto" (sized to the drawing)."""
    if scale == "fit" and paper == "auto":
        raise ValidationFailed("Choose a paper size, or a fixed scale for automatic paper size.")
    doc = load(path)
    legacy = legacy_vn.convert_document(doc) if convert_legacy_vietnamese else None
    unit_name = _INSUNITS.get(doc.header.get("$INSUNITS", 0)) if units == "auto" else units
    if scale != "fit" and unit_name is None:
        raise ValidationFailed(
            "The drawing does not say which unit it uses. Choose the unit, or use 'fit'."
        )

    cfg = config.Configuration(
        background_policy=config.BackgroundPolicy.WHITE,
        color_policy=config.ColorPolicy.BLACK if monochrome else config.ColorPolicy.COLOR,
        # Never open image files named inside an uploaded drawing.
        image_policy=config.ImagePolicy.RECT,
    )
    backend = ezpdf.PyMuPdfBackend()
    frontend = _Frontend(RenderContext(doc), backend, config=cfg)
    frontend.skipped = Counter()
    missing = _watch_glyphs(frontend)
    try:
        frontend.draw_layout(doc.modelspace())
        box = backend.player().bbox()
    except RecursionError as exc:
        raise OperationFailed("The drawing contains blocks that include themselves.") from exc
    if not box.has_data or max(box.size.x, box.size.y) <= 0:
        raise OperationFailed("There is nothing to draw in the model space.")
    width, height = box.size.x, box.size.y

    if scale == "fit":
        short, long = PAPERS[paper]
        page_w, page_h = (long, short) if width > height else (short, long)
        mm_per_unit = min(
            (page_w - 2 * MARGIN_MM) / width if width else math.inf,
            (page_h - 2 * MARGIN_MM) / height if height else math.inf,
        )
    else:
        assert unit_name is not None
        mm_per_unit = UNIT_MM[unit_name] / float(scale.partition(":")[2])
        need_w = width * mm_per_unit + 2 * MARGIN_MM
        need_h = height * mm_per_unit + 2 * MARGIN_MM
        if paper == "auto":
            page_w, page_h = need_w, need_h
        else:
            short, long = PAPERS[paper]
            page_w, page_h = (long, short) if width > height else (short, long)
            if need_w > page_w + 0.01 or need_h > page_h + 0.01:
                raise ValidationFailed(
                    f"At {scale} the drawing needs {need_w:.0f} x {need_h:.0f} mm, which does not "
                    f"fit on {paper}. Use a smaller scale, bigger paper or automatic size."
                )
    if max(page_w, page_h) > MAX_PAGE_MM:
        raise ValidationFailed(
            f"The page would be {page_w:.0f} x {page_h:.0f} mm, which is too large. "
            "Check the unit and use a smaller scale."
        )

    pdf = _exact_page(backend, mm_per_unit, width, height, page_w, page_h)
    warnings = _document_warnings(doc, legacy)
    if missing:
        sample = "".join(sorted(missing)[:8])
        warnings.append(
            f"{len(missing)} different characters have no glyph in the available fonts and are "
            f"drawn as empty boxes (e.g. {sample})."
        )
    if frontend.skipped:
        listed = ", ".join(f"{n} x {kind}" for kind, n in sorted(frontend.skipped.items()))
        warnings.append(f"Not drawn: {listed}.")
    if doc.modelspace().query("IMAGE"):
        warnings.append("Pictures referenced by the drawing are shown as empty frames.")
    return Rendered(
        pdf=pdf,
        paper_mm=(page_w, page_h),
        content_mm=(width * mm_per_unit, height * mm_per_unit),
        units=unit_name,
        mm_per_unit=mm_per_unit,
        warnings=warnings,
    )


def _exact_page(
    backend: Any, mm_per_unit: float, width: float, height: float, page_w: float, page_h: float
) -> bytes:
    """Draw the content alone at (nearly) the wanted scale, then centre it on the exact paper."""
    content_w, content_h = width * mm_per_unit, height * mm_per_unit
    # A margin keeps strokes on the edge visible and keeps the helper page from rounding to zero.
    helper = layout.Page(
        content_w + 2 * MARGIN_MM, content_h + 2 * MARGIN_MM, layout.Units.mm,
        margins=layout.Margins.all(MARGIN_MM),
    )  # fmt: skip
    drawn = backend.get_replay(helper, settings=layout.Settings(fit_page=False, scale=mm_per_unit))
    helper_w, helper_h = round(helper.width, 1), round(helper.height, 1)
    # ezdxf rounds the page to 0.1 mm, then truncates it to whole points and scales by that.
    longest_pt = max(helper_w, helper_h) * MM_TO_PT
    shrink = int(longest_pt) / longest_pt
    return mupdf.place_centre(
        drawn.get_pdf_bytes(),
        paper=(page_w * MM_TO_PT, page_h * MM_TO_PT),
        # ezdxf centres the content on the helper page: this is that centre as drawn.
        centre=(helper_w / 2 * MM_TO_PT * shrink, helper_h / 2 * MM_TO_PT * shrink),
        scale=1 / shrink,
    )


def to_png(pdf: bytes, target: Path, dpi: int, max_pixels: int) -> None:
    width, height = mupdf.first_page_size(pdf)
    if width / 72 * dpi * (height / 72 * dpi) > max_pixels:
        raise ValidationFailed("The picture would be too large. Lower the DPI or the paper size.")
    mupdf.first_page_png(pdf, target, dpi)


def to_svg(pdf: bytes, target: Path, paper_mm: tuple[float, float]) -> None:
    """SVG whose width and height are in millimetres, so it prints at the chosen scale."""
    svg = mupdf.first_page_svg(pdf)
    head = svg[svg.index("<svg") : svg.index(">", svg.index("<svg"))]
    sized = head
    for name, value in (("width", paper_mm[0]), ("height", paper_mm[1])):
        start = sized.index(f' {name}="') + len(name) + 3
        sized = sized[:start] + f"{value:.3f}mm" + sized[sized.index('"', start) :]
    target.write_text(svg.replace(head, sized, 1), encoding="utf-8")
