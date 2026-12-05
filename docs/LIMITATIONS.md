# Limitations

Known gaps. Anything we cannot do at high quality is listed here rather than hidden.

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
