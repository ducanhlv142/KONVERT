# KONVERT

One place to convert and edit files — PDF, Office, images, CAD, media, ebooks — with optional AI.
Private by design: runs on your own machine or server, files are deleted automatically.

Part of the KolfCOde ecosystem. **Status: Phase 2 (Office and images).** See `docs/LIMITATIONS.md`.

## Run

```bash
cp .env.example .env     # optional
docker compose up --build
```

Open http://localhost:3000, drop a PDF, pick an operation, run, download.

**Office:** Word/Excel/PowerPoint/ODF/RTF → PDF, Office ↔ Office, PDF → DOCX/TXT/HTML.
**Images:** convert (HEIC, AVIF, WebP, TIFF, SVG…), rotate, flip, crop, resize, adjust, compress, remove EXIF/GPS, straighten document photos, batch with ZIP download.

**PDF tools:** merge · split · rotate · reorder/delete pages (thumbnail grid) · extract · compress (lossless or lossy) · password · watermark · page numbers · stamp image · images ↔ PDF.

## Develop without Docker

Needs Python 3.12+, [uv](https://docs.astral.sh/uv/), Node 22, pnpm and a Redis on localhost.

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
