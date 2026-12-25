# Architecture

```mermaid
flowchart LR
  WEB[Next.js PWA] -->|/api proxy| API[FastAPI]
  API --> CORE[core: registry, detect, storage, pipeline]
  API -->|enqueue| REDIS[(Redis)]
  REDIS --> WORKER[Celery worker]
  WORKER --> CORE
  CORE --> PLUGINS[plugins/*]
  PLUGINS --> ENGINES[engines via adapters]
  WORKER -->|progress pub/sub| REDIS -->|SSE| API
  API & WORKER --> DB[(SQLite / PostgreSQL)]
  CORE --> FS[(Local storage, TTL)]
```

## Rules

- `core/` knows nothing about FastAPI or Celery, so the API, the worker and the future CLI share it.
- Plugins never import each other. Engines are reached only through adapters inside the plugin.
- Config comes from `KONVERT_*` environment variables (`core/config.py`); nothing else reads the environment.
- Logs carry ids, operation names and status only, never file names or contents.

## Adding an operation

Create `plugins/<group>/<name>.py`:

```python
class Params(BaseModel): ...


@register_operation
class MyOp:
    id = "pdf.compress"
    title = "Compress PDF"
    title_vi = "Nén PDF"
    group = "pdf"
    input_types = ["application/pdf"]
    output_types = ["application/pdf"]
    params_schema = Params

    def run(self, inputs, params, ctx): ...
    def validate_output(self, inputs, outputs): ...
```

The registry finds it on startup, `GET /api/operations` publishes its JSON Schema, and the web form is generated from that schema. Folders starting with `_` are loaded only when `KONVERT_ENABLE_DEBUG_PLUGINS=true`.

The page shows titles, options and messages in English until they are translated: `title_vi` in the operation, options in `apps/web/lib/terms.vi.json`, choices in `choices.json` and messages in `messages.vi.json`. `tests/test_translations.py` reads the sources and names whatever is missing.

Four hints tell the page what fits the chosen files. They are plain data, checked by `test_hints_for_the_page_name_real_options`; the operation still has to refuse what it cannot do.

| Where | Hint | Meaning |
| --- | --- | --- |
| `Field(json_schema_extra=…)` | `{"show_if": {"mode": ["ranges"]}}` | show the option only while another one has one of these values |
| | `{"only_for": ["svg"]}` | …only when a chosen file has one of these extensions |
| | `{"not_from": {"xlsx": ["docx"]}}` | choices to leave out for files with this extension |
| the operation | `needs = [[PDF], ["image/png"]]` | offer it only when the files include one of each list |

An option that is not shown is not sent, so the operation uses its default.

## Web page

A new operation needs no code in `apps/web`; only the page organiser, a note about locked PDFs and the nicer icons know operations by name. `/api/operations` tells it the title, group, accepted and produced file types and the options as JSON Schema; `components/schema-form.tsx` draws the options, `lib/tools.ts` does the search, the order of the groups and the formats on the board. A group it does not know still appears, after the others. `lib/formats.ts` holds the names people know for formats (kind, program or device); one that is missing there is shown under “Other”, so a plugin does not need it. `components/formats.tsx` (every format on the first page) and `components/format-dialog.tsx` (what do you have, what should it become) use it. `components/board.tsx` is the split-flap display with the lettering of `lib/letters.ts`; `components/departures.tsx` (start page) and `components/stage.tsx` (above the work) use it. `lib/look.ts` knows which results can be shown; a test compares it with the server. Colours are the variables at the top of `app/globals.css`, and `data-theme="dark"` on any element makes that part black in both themes; a small script in `app/layout.tsx` sets the theme before the first paint.

## Batch (`per_file`)

An operation with `per_file = True` takes one input and is repeated by the pipeline for every file of the job (own sub-directories, unique output names, errors prefixed with the file name, fidelity aggregated). Operations that combine files (merge, images → PDF) leave it `False`. The UI shows a hint, and a job with several outputs downloads as a ZIP.

## Adapters (Phase 2 additions)

| Adapter | Engine | Notes |
|---|---|---|
| `core/adapters/soffice.py` | LibreOffice | `convert(src, src_ext, target, out_dir, work_dir)`; one profile per call |
| `core/adapters/officetext.py` | python-docx / openpyxl / python-pptx | source text for the "missing words" check |
| `core/adapters/imaging.py` | Pillow, pillow-heif | open (size cap, orientation), save per format, lossless JPEG metadata strip |
| `core/adapters/scan.py` | OpenCV | page detection, perspective flattening, skew estimation |

## Local AI

`core/adapters/matting.py` wraps ONNX Runtime and U²-Net behind `alpha(image, model)`; `plugins/image/background.py` is the operation. Model files live in `KONVERT_MODELS_DIR`, are checked against pinned SHA-256 values on every use and are installed only by an explicit command. The worker container has no internet and mounts the models volume read-only.

## Ebooks

`core/adapters/calibre.py` runs `ebook-convert` / `ebook-meta` in a per-job settings folder; `core/adapters/pandoc.py` runs `pandoc --sandbox`, and Markdown/HTML go through a cleaned JSON syntax tree first. `core/adapters/proc.py` is the shared "run with a time limit and kill the whole process tree" helper. `plugins/ebook/common.py` reads the words of every format so each operation can compare input and output.

## Documents as text, data, archives (0.13)

`plugins/markup/` reads every format into Pandoc's JSON syntax tree, handles pictures there (`pictures.py`: embedded, or written next to the result) and writes the tree in the target format. PDFs go through a Word file and LibreOffice; the table of contents is our own, repeated until its page numbers are right. The result is read again and compared with the tree: words, headings, tables, formulas, pictures.

`plugins/data/` has one reader and one writer per format around plain Python values. `core/textfiles.py` finds the encoding of old text files.

`core/adapters/bsdtar.py` never unpacks to disk: it rewrites any archive as a TAR stream that Python reads entry by entry, so names, sizes and counts are checked before anything is written.

## CAD

`plugins/cad/render.py` draws the DXF model space with ezdxf, then places that vector page on paper of the exact size (ezdxf truncates page sizes to whole points). PNG and SVG are made from the same PDF, so one set of measurements covers all three.

## Media (Phase 4)

`core/adapters/ffmpeg.py` wraps `ffprobe` and `ffmpeg`: protocol and demuxer whitelists on every input, a kill timer at the job time limit, progress from `-progress`. `plugins/media/` decides per stream whether it can be copied into the target container or must be re-encoded.

## OCR (Phase 3)

`core/adapters/tesseract.py` runs one Tesseract process per page and gets, in one pass, a text-only PDF page (invisible GlyphLessFont text), per-word confidences (TSV) and plain text. `plugins/ocr/engine.py` renders pages with PyMuPDF (main thread), recognises them in a small thread pool (`KONVERT_OCR_WORKERS`), and lays each text layer over the original page with `show_pdf_page`. The page's own images and drawings are never re-encoded; orientation fixes are applied through `/Rotate` only. Pages with visible text are never OCR'd; `redo` mode strips an old invisible layer (redaction that removes text only) before OCR.

## Accounts

`apps/api/google.py` does the OpenID Connect code flow (PKCE, state and nonce in a 10-minute HttpOnly cookie); `core/accounts.py` keeps users and sessions. The browser gets a random session cookie, the database only its SHA-256. `apps/api/security.py::get_owner` is the single place that decides who a request belongs to: `user:<id>`, or an anonymous browser id when signing in is off or optional. Every route that touches files or jobs depends on it. Google's client secret is only given to the `api` container.

## Job isolation

The worker never opens a user's file. `core/isolation.py` starts one process per job (`python -m core.isolation`), passes the request through stdin and reads progress and the result as JSON lines. The child calls `sandbox.restrict` (`core/sandbox.py`, Landlock through ctypes) before it imports a plugin, so plugins and the engines they start inherit the limits. It does not get the database or Redis address. The parent accepts only plain files directly in the job folder as results. The time limit and cancellation send SIGTERM, which unwinds through the adapters so they stop their engines.

A plugin needs no changes for this, but it can only read its inputs and write to `ctx.work_dir`, `ctx.output_dir` and the temporary folder. A new engine that keeps data outside the system folders needs its path in `isolation._readable`.

## Job flow

1. `POST /api/uploads` → `PUT .../chunks/{n}` (any order, resumable) → `POST .../complete` (assembles, detects format).
2. `POST /api/jobs` validates operation, parameters, ownership and input type, stores the row, enqueues the task.
3. The worker updates the row and publishes progress on Redis; `GET /api/jobs/{id}/events` relays it as SSE (snapshot first, then updates).
4. `GET /api/jobs/{id}/outputs` lists the results with their sizes; `GET /api/jobs/{id}/preview?name=` shows one: a PNG for pictures and PDFs (drawn by the same locked-in process as the previews of uploads), the start of a text as plain text, or the file itself for media that browsers play.
5. `GET /api/jobs/{id}/download`, `DELETE /api/jobs/{id}` (cancels and removes files at once).
5. Celery beat runs `cleanup_expired` every minute (TTL default 1 hour).

**On one computer** (`apps/local.py`, `KONVERT.bat`, setting `KONVERT_LOCAL`) there is no Redis, worker or beat. `worker/queue.py` hands the job to a thread of the API process (`worker/local.py`), which waits for the same isolated job process; `core/events.py` passes events through memory; a thread runs the cleanup. The request limit is off, and only one API process may run, so this is not for a server. On Windows all processes belong to one job object and end together with the window.

## PDF/A

`core/adapters/ghostscript.py` runs Ghostscript (`-dSAFER`, `-dPDFA=n`, sRGB profile from its own ROM, UTF-16 title in a generated definition file) and also reads text back with `txtwrite`; `core/adapters/verapdf.py` runs veraPDF and parses its XML verdict. `plugins/pdf/archive.py` first removes JavaScript and attachments with pikepdf (`qpdf.strip_for_archive`), converts, then checks: page count, text with two readers, fonts that were not embedded, and the veraPDF verdict. A result that fails any hard check is reported as not ok.
