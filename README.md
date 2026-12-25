# KONVERT

One place to convert and edit files — PDF, Office, images, drawings, CAD, media, ebooks, Markdown and LaTeX, data, contacts and calendars, subtitles, fonts, archives — with optional AI.
Private by design: runs on your own machine or server, files are deleted automatically.

Part of the KUVKO ecosystem. **Status: v0.16.1.** See `docs/LIMITATIONS.md`.

## Run on Windows with a double click

Double-click **`KONVERT.bat`**. The page opens in the browser at http://localhost:3000; closing the window stops everything. No Docker and no Redis needed. The first start, and the first one after an update, builds the web page, which takes about a minute.

Once before the first start, with Python 3.12+, [uv](https://docs.astral.sh/uv/) and [Node 22](https://nodejs.org):

```powershell
uv sync
```

```powershell
corepack pnpm install
```

LibreOffice, FFmpeg, Tesseract, Calibre, Pandoc and Ghostscript are used when they are installed in their usual folders; the window lists what is missing and what it is for. Only this computer can open the page. Files are in the `data` folder and are deleted after an hour, as with Docker. On other systems: `python -m apps.local`.

## Run with Docker

```bash
cp .env.example .env     # optional
docker compose up --build
```

Open http://localhost:3000, drop a file, press the format it should become, look at the result, download. Or start with the format: every one KONVERT reads is on the first page.

**Office:** Word/Excel/PowerPoint/ODF/RTF → PDF, Office ↔ Office, PDF → DOCX/TXT/HTML; reads Pages, Numbers, Keynote and WordPerfect.
**Images:** convert (HEIC, AVIF, WebP, TIFF, SVG, PSD, ICO, JPEG 2000…), rotate, flip, crop, resize, adjust, compress, remove EXIF/GPS, straighten document photos, batch with ZIP download.

**OCR (Vietnamese + English):** scanned PDF → searchable PDF (the scan itself is kept untouched), photos/scans → searchable PDF, PDF/image → TXT, with a confidence report per page.

**Video and audio:** convert (MP4, MKV, WebM, MOV, AVI, WMV, FLV, MPG, TS, 3GP; MP3, M4A, WAV, FLAC, OGG, Opus, AAC, ALAC, AIFF, WMA, AC3), extract sound, pictures or subtitles, trim, compress/resize, video → animated GIF/WebP.

**Ebooks:** EPUB, MOBI, AZW3, FB2, LIT, LRF, PDB, DOCX, TXT → each other, PDF, RTF and HTML; EPUB from a document; comics (CBZ, CBR) → PDF.

**Documents as text:** Markdown, HTML, LaTeX, Typst, reStructuredText, Org, AsciiDoc, MediaWiki, notebooks ↔ each other, Word, PDF, PowerPoint.

**Data:** Excel, CSV, TSV, JSON, JSON Lines, YAML, TOML, XML → each other, Markdown and HTML tables.

**Subtitles, fonts, archives:** SRT/VTT/ASS with time shift · TTF/OTF/WOFF/WOFF2 · ZIP, 7z, RAR, TAR, CAB, ISO → ZIP or TAR.

**Contacts and calendars:** VCF ↔ Excel, CSV · ICS ↔ Excel, CSV.

**Drawings:** CorelDRAW, Visio, Publisher, PageMaker, OpenDocument, EMF/WMF, XPS, SVG → PDF, SVG, PNG, JPG, WebP, TIFF.

**CAD:** DWG/DXF → PDF, PNG, SVG at a fixed scale, DWG → DXF, old Vietnamese fonts (TCVN3, VNI) read as Unicode.

**PDF tools:** merge · split · rotate · reorder/delete pages (thumbnail grid) · extract · compress (lossless or lossy) · password · watermark · page numbers · stamp image · images ↔ PDF · tables → Excel · pages → PowerPoint · PDF/A.

### Sign in with Google

Without this step KONVERT has no accounts: everybody who can reach the address can use it (each browser sees only its own files). To require a Google account:

1. In the [Google Cloud Console](https://console.cloud.google.com/apis/credentials) create a project, fill in the consent screen (scopes `openid`, `email`, `profile` are enough) and create an **OAuth client ID** of type *Web application*.
2. Add the redirect URI `<address>/api/auth/google/callback`, for example `http://localhost:3000/api/auth/google/callback`. Google accepts `http://` only for localhost; any other address needs HTTPS.
3. Put the values into `.env` (never commit them) and run `docker compose up -d` again:

```
KONVERT_PUBLIC_URL=http://localhost:3000
KONVERT_GOOGLE_CLIENT_ID=...
KONVERT_GOOGLE_CLIENT_SECRET=...
KONVERT_ALLOWED_EMAILS=you@gmail.com,@your-company.com
```

`KONVERT_ALLOWED_EMAILS` empty lets **every** Google account in. `KONVERT_LOGIN_REQUIRED=false` makes signing in optional.

### Is this machine able to lock jobs in?

```bash
docker compose exec worker python -m core.sandbox
```

If it says that Landlock works, set `KONVERT_JOB_ISOLATION=required` in `.env`. See `docs/LIMITATIONS.md`.

### DWG

With Docker there is nothing to install: the image contains LibreDWG. Without Docker, install one of these:

- [ODA File Converter](https://www.opendesign.com/guestfiles/oda_file_converter) (Windows, macOS, Linux; check its terms for your use). On Windows it is found in its default folder; otherwise set `KONVERT_ODA_CMD` to the full path of the program.
- [LibreDWG](https://github.com/LibreDWG/libredwg/releases/tag/0.15): unpack `libredwg-0.15-win64.zip` into the folder `engines\libredwg-0.15` of this project, where `KONVERT.bat` finds it. When you start the parts yourself, set `KONVERT_DWG2DXF_CMD` to the full path of `dwg2dxf.exe`. On Linux run `docker/install-libredwg.sh`.

Without a reader, `KONVERT.bat` says so in its window and the page does not offer DWG.

## Develop without Docker

`python -m apps.local` (or `KONVERT.bat`) runs everything without Redis, see above. To run the parts as on a server:

Needs Python 3.12+, [uv](https://docs.astral.sh/uv/), Node 22, pnpm and a Redis on localhost.
OCR needs Tesseract 5 with the `vie`, `eng` and `osd` models (set `KONVERT_TESSERACT_CMD` and
`KONVERT_TESSDATA_DIR` if they are not in the default place); Office conversion needs LibreOffice, media needs FFmpeg; ebooks need Calibre (`ebook-convert`) and Pandoc (also used for Markdown, LaTeX…); 7z and RAR need `bsdtar` (Linux package `libarchive-tools`; part of Windows); DXF needs no extra program, DWG needs one of the readers below.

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
