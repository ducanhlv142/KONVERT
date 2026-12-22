# KONVERT

One place to convert and edit files — PDF, Office, images, CAD, media, ebooks — with optional AI.
Private by design: runs on your own machine or server, files are deleted automatically.

Part of the KUVKO ecosystem. **Status: Local AI (background removal), v0.8.0.** See `docs/LIMITATIONS.md`.

## Run

```bash
cp .env.example .env     # optional
docker compose up --build
```

Open http://localhost:3000, drop a PDF, pick an operation, run, download.

**Office:** Word/Excel/PowerPoint/ODF/RTF → PDF, Office ↔ Office, PDF → DOCX/TXT/HTML.
**Images:** convert (HEIC, AVIF, WebP, TIFF, SVG…), rotate, flip, crop, resize, adjust, compress, remove EXIF/GPS, straighten document photos, batch with ZIP download.

**OCR (Vietnamese + English):** scanned PDF → searchable PDF (the scan itself is kept untouched), photos/scans → searchable PDF, PDF/image → TXT, with a confidence report per page.

**Video and audio:** convert (MP4, MKV, WebM, MOV; MP3, M4A, WAV, FLAC, OGG, Opus), extract sound, trim, compress/resize, video → GIF.

**PDF tools:** merge · split · rotate · reorder/delete pages (thumbnail grid) · extract · compress (lossless or lossy) · password · watermark · page numbers · stamp image · images ↔ PDF.

## Develop without Docker

Needs Python 3.12+, [uv](https://docs.astral.sh/uv/), Node 22, pnpm and a Redis on localhost.
OCR needs Tesseract 5 with the `vie`, `eng` and `osd` models (set `KONVERT_TESSERACT_CMD` and
`KONVERT_TESSDATA_DIR` if they are not in the default place); Office conversion needs LibreOffice, media needs FFmpeg; ebooks need Calibre (`ebook-convert`) and Pandoc; CAD (DXF) needs no extra program.

```bash
uv sync && pnpm install
make dev-api      # terminal 1
make dev-worker   # terminal 2 (worker + beat)
make dev-web      # terminal 3
make test && make lint
```

## Layout

`core/` shared logic · `plugins/` operations · `apps/api` FastAPI · `worker/` Celery · `apps/web` Next.js · `docs/`

More: [architecture](docs/ARCHITECTURE.md) · [limitations](docs/LIMITATIONS.md) · [licenses](docs/LICENSES.md)
