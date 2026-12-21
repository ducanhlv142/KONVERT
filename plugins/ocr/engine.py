"""OCR orchestration shared by the OCR operations (adapters do the engine work).

Flow for a PDF: decide per page whether it needs OCR, render it (main thread: PyMuPDF is not
thread-safe), then detect orientation and recognise text in a small thread pool (each call is a
separate Tesseract process), and finally lay each text layer over its original page.
"""

from __future__ import annotations

import threading
import unicodedata
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from core.adapters import imaging, mupdf, officetext, scan, tesseract
from core.config import get_settings
from core.registry import FidelityReport

Language = Literal["vie", "eng", "vie+eng"]
Resolution = Literal["auto", "200", "300", "400", "600"]
Mode = Literal["skip", "redo"]

LOW_CONFIDENCE = 60.0  # mean word confidence (0-100) below which a page is flagged
MAX_LAYER_LOSS = 0.02  # share of recognised words allowed to be missing from the PDF text layer
MAX_TILT = 3.5  # degrees; Tesseract reads tilted lines wrongly beyond this, yet confidently


@dataclass
class PageResult:
    index: int  # zero-based
    status: Literal["ocr", "skipped"]
    text: str = ""
    confidence: float | None = None
    words: int = 0
    rotated: int = 0  # clockwise degrees added to make the page upright
    unread_scan: bool = False  # skipped for its real text, but mostly an image
    tilt: float = 0.0  # estimated tilt of the text lines in degrees
    low_dpi: float | None = None  # set when the scan is too coarse to read reliably


@dataclass
class OcrRun:
    language: str
    pages: list[PageResult] = field(default_factory=list)

    @property
    def ocr_pages(self) -> list[PageResult]:
        return [p for p in self.pages if p.status == "ocr"]

    def details(self) -> dict[str, object]:
        ocr = self.ocr_pages
        weighted = sum((p.confidence or 0) * p.words for p in ocr)
        words = sum(p.words for p in ocr)
        return {
            "language": self.language,
            "pages_ocr": len(ocr),
            "pages_skipped": len(self.pages) - len(ocr),
            "mean_confidence": round(weighted / words, 1) if words else None,
            "rotated_pages": [p.index + 1 for p in ocr if p.rotated],
            "low_confidence_pages": [
                p.index + 1
                for p in ocr
                if p.words and p.confidence is not None and p.confidence < LOW_CONFIDENCE
            ],
        }


# Results of `run` handed to `validate_output` of the same operation, keyed by output path.
# Both calls happen in the same worker process, one after the other.
_runs: dict[str, OcrRun] = {}
_runs_lock = threading.Lock()


def remember(out: Path, run: OcrRun) -> None:
    with _runs_lock:
        _runs[str(out)] = run


def recall(out: Path) -> OcrRun | None:
    with _runs_lock:
        return _runs.pop(str(out), None)


def choose_dpi(native: float | None, resolution: str) -> int:
    """Render resolution: fixed, or (auto) the scan's own resolution kept within 150-400 dpi."""
    if resolution != "auto":
        return int(resolution)
    if native is None:
        return 300
    return int(min(max(native, 150), 400))


def _recognise(
    image: Path, language: str, dpi: int, work_dir: Path, name: str, auto_rotate: bool
) -> tuple[tesseract.OcrPage, int, float]:
    angle = tesseract.detect_rotation(image) if auto_rotate else 0
    if angle:
        imaging.rotate_file(image, angle)
    page_ocr = tesseract.ocr_page(image, language, dpi, work_dir, name)
    return page_ocr, angle, scan.tilt_of(image)


@contextmanager
def _page_pool() -> Iterator[ThreadPoolExecutor]:
    """Thread pool that drops the queued pages when a page fails or the job is stopped."""
    pool = ThreadPoolExecutor(max_workers=get_settings().ocr_workers)
    try:
        yield pool
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


def ocr_pdf(
    src: Path,
    out: Path,
    work_dir: Path,
    *,
    language: str,
    mode: str = "skip",
    auto_rotate: bool = True,
    resolution: str = "auto",
    progress: Callable[[float, str], None] = lambda _f, _m: None,
) -> OcrRun:
    """Write `out`: `src` with an invisible OCR text layer on every page that needs one."""
    tesseract.require(language)
    work_dir.mkdir(parents=True, exist_ok=True)
    run = OcrRun(language=language)
    results: dict[int, PageResult] = {}
    with mupdf.open_doc(src) as doc:
        todo: list[int] = []
        for i in range(doc.page_count):
            kind = mupdf.page_text_kind(doc[i])
            if kind == "visible" or (kind == "invisible" and mode == "skip"):
                stamped = kind == "visible" and mupdf.looks_like_stamped_scan(doc[i])
                results[i] = PageResult(index=i, status="skipped", unread_scan=stamped)
            else:
                if kind == "invisible":
                    mupdf.strip_text(doc[i])
                todo.append(i)

        futures: dict[int, Future[tuple[tesseract.OcrPage, int, float]]] = {}
        coarse: dict[int, float | None] = {}
        with _page_pool() as pool:
            for i in todo:
                page = doc[i]
                image = work_dir / f"page{i + 1:05d}.png"
                coarse[i] = mupdf.low_resolution_scan(page)
                dpi = mupdf.render_for_ocr(
                    page, choose_dpi(mupdf.native_dpi(page), resolution), image
                )
                futures[i] = pool.submit(
                    _recognise, image, language, dpi, work_dir, f"page{i + 1:05d}", auto_rotate
                )
            for done, i in enumerate(todo, start=1):
                page_ocr, angle, tilt = futures[i].result()
                page = doc[i]
                if angle:
                    mupdf.set_rotation(page, page.rotation + angle)
                if page_ocr.word_count:
                    mupdf.add_text_layer(page, page_ocr.layer_pdf)
                results[i] = PageResult(
                    index=i,
                    status="ocr",
                    text=page_ocr.text,
                    confidence=page_ocr.mean_confidence,
                    words=page_ocr.word_count,
                    rotated=angle,
                    tilt=tilt,
                    low_dpi=coarse[i],
                )
                progress(done / max(len(todo), 1), f"Recognised page {i + 1}")
        mupdf.save_pdf(doc, out)
    run.pages = [results[i] for i in sorted(results)]
    return run


def ocr_image(
    src: Path, work_dir: Path, *, language: str, auto_rotate: bool = True
) -> tuple[list[str], OcrRun]:
    """OCR every frame of an image file. Returns the text of each frame and the run summary."""
    tesseract.require(language)
    frames = imaging.frames_for_ocr(src, work_dir / "frames")
    run = OcrRun(language=language)
    with _page_pool() as pool:
        futures = [
            pool.submit(_recognise, img, language, dpi, work_dir, f"frame{n:04d}", auto_rotate)
            for n, (img, dpi) in enumerate(frames)
        ]
        for n, future in enumerate(futures):
            page_ocr, angle, tilt = future.result()
            run.pages.append(
                PageResult(
                    index=n,
                    status="ocr",
                    text=page_ocr.text,
                    confidence=page_ocr.mean_confidence,
                    words=page_ocr.word_count,
                    rotated=angle,
                    tilt=tilt,
                )
            )
    return [p.text for p in run.pages], run


def report(run: OcrRun | None, layer_pdf: Path | None = None) -> FidelityReport:
    """Fidelity report: confidence per page and, for PDFs, whether the text layer reads back."""
    if run is None:
        return FidelityReport(ok=False, warnings=["OCR statistics are missing for this result."])
    warnings: list[str] = []
    details = run.details()
    ocr = run.ocr_pages
    if not ocr:
        warnings.append("Every page already has text, so nothing was recognised.")
    for p in run.pages:
        if p.unread_scan:
            warnings.append(
                f"Page {p.index + 1}: not recognised because it already has some text, although "
                "it looks like a scan. Its picture is not searchable."
            )
    for p in ocr:
        if p.low_dpi is not None:
            warnings.append(
                f"Page {p.index + 1}: the scan is only about {p.low_dpi:.0f} DPI, so many words and "
                "accents are likely wrong even if the confidence looks fine. Scan it again at "
                "300 DPI."
            )
        if p.tilt > MAX_TILT:
            warnings.append(
                f"Page {p.index + 1}: the text is tilted by about {p.tilt:.0f} degrees, so words "
                "may be wrong or out of order. Straighten the picture and run OCR again."
            )
        if p.words == 0:
            warnings.append(f"Page {p.index + 1}: no text was recognised.")
        elif p.confidence is not None and p.confidence < LOW_CONFIDENCE:
            warnings.append(
                f"Page {p.index + 1}: low recognition confidence ({p.confidence:.0f}%). "
                "Check this page."
            )
    if layer_pdf is not None and ocr:
        indexes = [p.index for p in ocr if p.words]
        if indexes:
            extracted = " ".join(mupdf.page_texts(layer_pdf, indexes))
            recognised = " ".join(p.text for p in ocr if p.words)
            loss, examples = officetext.missing_ratio(recognised, extracted)
            details["text_layer_missing_ratio"] = round(loss, 4)
            if loss > MAX_LAYER_LOSS:
                warnings.append(
                    f"{loss:.0%} of the recognised words cannot be read back from the PDF "
                    f"(e.g. {', '.join(examples)})."
                )
    ok = bool(ocr) and not warnings
    return FidelityReport(ok=ok, warnings=warnings, details=details)


def join_pages(texts: list[str]) -> str:
    """Pages separated by a blank line and a form feed, so editors and scripts can split them."""
    body = "\n\n\f".join(unicodedata.normalize("NFC", t).strip("\n") for t in texts)
    return body + "\n"
