# KONVERT

One place to convert and edit files — PDF, Office, images, CAD, media, ebooks — with optional AI.
Private by design: runs on your own machine or server, files are deleted automatically.

Part of the KolfCOde ecosystem. **Status: Phase 0 (skeleton).** The pipeline works end to end; conversion plugins arrive from Phase 1. See `docs/LIMITATIONS.md`.

## Run

```bash
cp .env.example .env     # optional
docker compose up --build
```

Open http://localhost:3000, drop a file, pick **Echo (debug)**, run, download.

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
