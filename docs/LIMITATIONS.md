# Limitations

Known gaps. Anything we cannot do at high quality is listed here rather than hidden.

## Phase 2 (Office and images)

- **Background removal is not included.** It needs an ML model download (U²-Net/rembg-class) that we do not ship or fetch silently. It comes with the AI phase, behind an adapter, with the model licence documented.
- **PDF → DOCX** uses pdf2docx. Text, fonts, images and ruled tables are rebuilt; **borderless tables, multi-column magazine layouts and complex vector art are not rebuilt faithfully**, and a scanned PDF has no text layer to convert (the job warns "run OCR first" instead of returning an empty document). Always check the result; the fidelity report only counts what it can measure.
- **Office → PDF fonts.** LibreOffice substitutes fonts it does not have. Arial, Times New Roman, Courier New and Calibri map to metric-compatible fonts (Liberation, Carlito). Cambria's metric twin Caladea has no Vietnamese glyphs for many tone-marked letters (words were split letter by letter), so the conversion profile maps Cambria to Liberation Serif. Documents in other proprietary fonts (e.g. Segoe UI, Be Vietnam Pro) fall back to DejaVu/Liberation: line breaks and page counts can differ from Word. Embed the fonts in the source file or add them to the worker image. The fidelity report compares words of the source with the PDF text and warns above 5 % missing.
- **Macros** are disabled in the LibreOffice profile (`MacroSecurityLevel` very high, links never updated) and each job runs in a fresh profile in its own process group with a timeout. This is configuration, not a sandbox, and we have no end-to-end test with a malicious macro document (an earlier attempt could not make the control macro fire, so it proved nothing and was removed).
- **Spreadsheets:** CSV export writes the first sheet only. Wide sheets are paginated by LibreOffice's print layout when exported to PDF (columns can spill to extra pages).
- **LibreOffice start-up** costs about one to three seconds per file because each job needs its own profile (isolation over speed). Large batches of Office files are therefore slow.
- **Images:** HEIC/AVIF are read and written through Pillow plugins (libheif / libavif codecs). Encoder availability depends on the wheel build; if a codec is missing the job fails with a clear message. Animated GIF/WebP and multi-page TIFF are split into frames by *Convert*; the edit operations (rotate, crop, ...) refuse multi-frame files rather than silently keeping only the first frame.
- **Metadata:** *Remove EXIF/GPS* edits JPEGs at byte level (pixels untouched; a minimal orientation tag is kept so the picture is not shown sideways). For PNG/WebP/TIFF the image is re-saved. Other containers (XMP in PDF, MakerNotes in RAW) are not handled; RAW photos are unsupported.
- **Straighten document photo** finds the page as the largest four-sided region and flattens it using a pinhole-camera estimate of the aspect ratio (principal point assumed at the image centre). It needs a page that contrasts with the background and whose four corners are visible; otherwise it only corrects rotation. Extreme angles or curved (book) pages are not flattened.
- **Image previews** (thumbnails in the file list) are rendered inside the API process like PDF thumbnails (size-capped, cached). They share the Phase 7 hardening item.
- The pixel cap (`KONVERT_MAX_IMAGE_PIXELS`, default 100 MP) refuses larger images instead of exhausting memory; SVGs are rasterised by MuPDF, which never loads external resources.

## Phase 1 (PDF)

- **Merge** keeps pages but drops document-level structure: bookmarks, AcroForm fields and named destinations of the inputs are not carried over. Split/extract/organize have the same limit for forms and bookmarks.
- **Lossy compression** downsamples and re-encodes raster images only (PyMuPDF `rewrite_images`). Text-only PDFs shrink only through the lossless level. We evaluated Ghostscript `pdfwrite`: it re-encoded Vietnamese text so that extraction broke ("nghĩa" → "ngh)a"), whatever flags we tried, so it is not used. Each compress job re-checks extracted text and warns if it differs.
- **Watermark / page numbers / stamps** need a Unicode TTF (DejaVu in the Docker image; `KONVERT_FONT_PATH` to override). Without one, non-ASCII text is refused rather than drawn as boxes. Stamped images are embedded as-is (JPEG/PNG), so they are not resampled; there is no opacity control for image stamps and placement is by percentage, not by dragging yet.
- **Page thumbnails** are rendered inside the API process (cached on disk, size-capped), not in the sandboxed worker. A malicious PDF reaches the renderer there. Moving previews into the worker is on the Phase 7 hardening list.
- **Passwords** typed for protect/unlock travel through the task queue and the job row, and are overwritten with `***` when the job ends (success, failure, cancel). They are not logged, but are briefly present in Redis and SQLite.
- Encrypted PDFs must be unlocked first; the other operations refuse them with a clear message. Owner-only restrictions (print/copy) are advisory, as in every PDF reader.
- Split by size is greedy and approximate (a single page larger than the limit still gets its own file). It re-saves repeatedly, so it is slow on very large files.
- Page rotation on pages that already carry `/Rotate` is handled for overlays (verified for 0/90/180/270), but PDFs with unusual `CropBox`/`MediaBox` offsets are untested.
- Not yet in Phase 1: fill forms, redaction, metadata editing, crop, compare, edit text (later phases).

## Phase 0

- No conversion engines yet; the only operation is `_debug.echo`.
- **Sandboxing is container-level only** (non-root, read-only filesystem, no capabilities, CPU/RAM limits, worker on a network without internet). It is not a defence against a hostile file exploiting an engine. gVisor/nsjail is planned for hardening (Phase 7).
- Upload type checks detect the format and flag extension mismatches but do not yet block anything; zip-bomb limits arrive with the archive/Office plugins.
- No user accounts. Ownership is an anonymous cookie: clearing cookies loses access to files until the TTL deletes them. Do not expose the service to untrusted users without adding auth.
- SQLite is shared by API and worker through a volume (WAL mode). Fine for one host; use PostgreSQL for anything bigger.
- Behind a reverse proxy, disable response buffering for `/api/jobs/*/events` (we send `X-Accel-Buffering: no`; other proxies may need their own setting).
- The Docker setup has been written and validated (`docker compose config`, a clean install of the image's Python layout) but the images were not built in the environment where Phase 0 was authored. First `docker compose up --build` on a real host is the real test.
