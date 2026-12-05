# Limitations

Known gaps. Anything we cannot do at high quality is listed here rather than hidden.

## Phase 0

- No conversion engines yet; the only operation is `_debug.echo`.
- **Sandboxing is container-level only** (non-root, read-only filesystem, no capabilities, CPU/RAM limits, worker on a network without internet). It is not a defence against a hostile file exploiting an engine. gVisor/nsjail is planned for hardening (Phase 7).
- Upload type checks detect the format and flag extension mismatches but do not yet block anything; zip-bomb limits arrive with the archive/Office plugins.
- No user accounts. Ownership is an anonymous cookie: clearing cookies loses access to files until the TTL deletes them. Do not expose the service to untrusted users without adding auth.
- SQLite is shared by API and worker through a volume (WAL mode). Fine for one host; use PostgreSQL for anything bigger.
- Behind a reverse proxy, disable response buffering for `/api/jobs/*/events` (we send `X-Accel-Buffering: no`; other proxies may need their own setting).
- The Docker setup has been written and validated (`docker compose config`, a clean install of the image's Python layout) but the images were not built in the environment where Phase 0 was authored. First `docker compose up --build` on a real host is the real test.
