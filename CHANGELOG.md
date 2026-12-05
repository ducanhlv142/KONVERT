# Changelog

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
