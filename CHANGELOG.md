# Changelog

## 0.2.0 — Phase 1: PDF core

- Operations: merge, split (ranges / every N / each page / bookmarks / max size), rotate, reorder-rotate-delete-duplicate pages, extract, compress (lossless + low/medium/high), add/remove password (AES-256), text watermark, page numbers, image stamp (signature/seal), images → PDF, PDF → images.
- Adapters: `core/adapters/qpdf.py` (pikepdf), `core/adapters/mupdf.py` (PyMuPDF). Page-range parser in `core/pagespec.py`.
- Contract: `min_inputs`/`max_inputs`, `title_vi`, `secret_params`, `validate_output(inputs, outputs, params)`; `BaseOperation` defaults. Every job returns a fidelity report (page counts, text preserved).
- API: PDFs report `pages`/`encrypted` after upload; `GET /api/files/{id}/pages/{n}/thumb`; job input-count validation; passwords scrubbed from the DB after the job.
- UI: operation list filtered to what fits the selected files, file ordering for merge, thumbnail grid (drag or arrow buttons, rotate, delete, duplicate), password fields, fidelity warnings, ZIP for multi-file results.
- Fixed while building: duplicated pages shared one page object (rotating one rotated both); overlay font names collided across runs and lost glyphs; overlays on pages with `/Rotate` were misplaced.
- Decision: lossy compression uses PyMuPDF image rewriting, not Ghostscript (see LIMITATIONS).

## 0.1.0 — Phase 0: project skeleton

- Monorepo: `core/` (config, storage, registry, detect, pipeline, db, cleanup), `plugins/`, `apps/api` (FastAPI), `worker/` (Celery), `apps/web` (Next.js).
- Chunked, resumable uploads; random ids; filename sanitising; per-browser ownership via anonymous cookie.
- Jobs on Celery + Redis with progress streamed to the browser over SSE; download and delete-now endpoints.
- TTL cleanup (Celery beat) that never removes inputs of active jobs and expires stuck jobs.
- Plugin registry with auto-scan; `GET /api/operations` exposes JSON Schema; the UI renders the parameter form from it.
- `_debug.echo` operation (debug builds only) to exercise the pipeline end to end.
- Security basics: rate limit, strict CORS, security headers, non-root read-only containers, internal-only worker network, metadata-only logs.
- UI: drop zone with paste support, vi/en, dark mode, PWA manifest.
- CI: ruff, mypy, pytest, tsc, eslint, vitest, Playwright smoke test.
