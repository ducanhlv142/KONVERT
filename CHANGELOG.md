# Changelog

## 0.16.1 — DWG after a double click

- **`KONVERT.bat` finds a DWG reader** (ODA File Converter, or LibreDWG in the folder `engines`), says in its window when there is none, and the page then no longer offers DWG only to refuse it.
- The window also names missing language data for text recognition and missing models for background removal, and looks for them and for veraPDF in `engines`.
- **Fixed:** when the first two jobs after the start came at the same moment, one of them could wait for ever. A job that cannot be started is now shown as failed.

## 0.16.0 — Every format in sight, and a double click to start

- **What do you have?** All 139 formats are on the first page now, in groups people know (PDF and Word, Excel, pictures, video, music, drawings, ebooks…) and with the program or device they come from: DWG AutoCAD, HEIC iPhone, AZW3 Kindle. The search finds them by these names, too.
- **Two questions instead of a long list:** press a format, or “From” and “To” on the board, and a window asks what it should become. It also offers the tools that keep the kind of the file, such as merging and compressing. This replaces the drop-down list of the browser, which hid most formats and listed JPG and PNG under “PDF”.
- After a file is given, the formats it can become are in the same groups.
- **`KONVERT.bat`** starts everything on Windows with a double click, without Docker and Redis, and opens the browser. Closing the window stops everything. `python -m apps.local` does the same elsewhere.
- Cancelling a job on Windows also ends the program that was converting.

## 0.15.0 — A new page, and more formats

**The web page was designed anew** around one idea: a departures board that says what becomes what.

- **Start page:** the board is a control now. Choose “From” and “To” right on it, or one of six popular routes below it. Next to it is the place for the file.
- **After a file is given,** the formats it can become are buttons; one press picks the right tool. Several files show only what all of them can become together.
- **The board stays above the work:** the flaps turn while a file is converted and stop at the result, with a tick or a cross, the time and the report below.
- **The result can be looked at before it is downloaded:** pictures, the first page of a PDF, text, video and sound. With several results each one is shown and can be downloaded by itself; before there was only the ZIP. Compressing shows how much smaller the file became.
- **All tools** are a compact index in up to three columns that folds into groups on a phone. Black, white and KUVKO violet replace the colour of every group.
- New sign-in page; files dropped anywhere are welcomed by the whole window; keyboard and screen readers can skip to the content.

New formats:

- **Contacts** (`contacts.convert`): VCF ↔ Excel and CSV, for iPhone, Android, Outlook and Google Contacts. Vietnamese names are split and joined in the right order, and the 0 that Excel removes from phone numbers is put back.
- **Calendars** (`contacts.calendar`): ICS ↔ Excel and CSV, with time zones, repeated events and guests.
- **Drawings** (`drawing.convert`): CorelDRAW (CDR, CMX), Visio (VSD, VSDX), Publisher, PageMaker, OpenDocument drawings, WPG, EMF, WMF, XPS and SVG → PDF, SVG, PNG, JPG, WebP, TIFF.
- **Office** tools also read Pages, Numbers, Keynote, WordPerfect and the flat XML files of LibreOffice. When a Pages, Numbers or Keynote file carries the PDF that Apple's program made, exactly that one is given.

Fixed:

- SVG files without a size, or with one in millimetres, came out in the wrong size.
- Office files with a password say so, instead of “damaged”.
- A file that LibreOffice opens with the wrong program (a table read as plain text, for example) is refused instead of giving a strange PDF.
- “Office to PDF” warns when the words of the original could not be read for the comparison, which happens with damaged files that LibreOffice repairs on its own.

## 0.14.1 — Every tool works as it opens

Every tool was run once with the options the page starts with. What did not give a result, or offered something that could not work, was changed:

- **Only what fits is offered.** The formats a file cannot become are left out (Excel → Word, Word → Word, Word → PDF in “Documents as text”, which would lose the layout), and options that do nothing with the file or the chosen format are hidden, such as the quality of a PNG or the size limit when splitting by bookmarks.
- **Split PDF** starts with one file per page; the old ranges `1-3,4-6` failed for every PDF with fewer than 6 pages.
- **HTML → RTF** never worked; it does now.
- **Resize image** starts with a width of 1280 px instead of no size at all.
- **MP4 with subtitles → MKV** failed, because MKV cannot hold the subtitle format of MP4 files. They are stored as SRT now; ASS and other formats are still copied with their styles.
- **Images to PDF** also takes PSD, JPEG 2000, TGA, ICO, QOI and the other formats that can only be read. For a moving picture it says that only the first one is used.
- **Stamp image** takes the PDF and the picture in any order and is offered only when both are there. **Make an EPUB** is no longer offered for a picture alone.
- A field that must be filled in, such as the text of a watermark, is pointed out before anything is sent.
- Previews of pictures appear sooner: they no longer wait for the PDF engine to load.
- An upload can be stopped; the part already sent is deleted from the server at once.
- After a reload, the list of recent results follows conversions that are still running.
- Connection errors are shown in Vietnamese too.

Every offered pair of formats was tried as well (787 of them), and pictures with unusual colours against every format. Wrong results that this brought to light:

- **Greys with 16 bits** (scanners, medical and scientific pictures), 32 bits or decimals came out almost white as JPG, WebP, PDF and others, without a warning.
- **Transparent pictures** became black as GIF. PNG and GIF files with a palette or one transparent colour, as many logos are, lost their transparent ground as WebP, AVIF, TIFF, HEIC and BMP, and when the brightness was changed.
- **Edited TIFF files** could be unreadable, because they kept the storage details of the old file.
- **A Word file that ends with a table → TXT** let LibreOffice write without end until the disk was full. This is fixed, and any result that grows out of proportion is stopped now. On Windows, LibreOffice is also really ended when it takes too long.
- Two false alarms are gone: lost “raw html” in MediaWiki files, and the title of a book made from a TXT file.

## 0.14.0 — New web page

- **New look in the KUVKO colours**, light and dark (follows the system, can be switched). A split-flap board shows what becomes what: it cycles through examples on the start page, spins while a file is converted and settles on the result. Movement is switched off for people who asked their system for less of it.
- **Tools as cards** in groups, with a search that needs no accents and understands formats and everyday names (`heic jpg`, `gop pdf`, `word sang pdf`). Choose the tool first or the file first; the format typed in the search is already selected.
- **Everything in Vietnamese and English**: all option names, explanations and choices, and also progress, errors and the warnings about the result. A test fails when a new text has no translation.
- **Recent results** with the time left, download and delete.
- Files can be dropped anywhere on the page or pasted; format tiles, switches and sliders replace the long menus. A conversion no longer starts with the format the file already has.

Fixed:

- The first upload of a new visitor could be lost when the page asked for the list of jobs at the same moment: two sessions were created. Only uploading starts a session now.
- ISO images were converted but not offered on the page.
- Palm books could not be written with Calibre 7 (Ubuntu); KONVERT writes them itself.
- Wrong options are named by their title, not by an internal name.

## 0.13.0 — Many more formats

New groups:

- **Documents as text** (`markup.convert`): Markdown, HTML, LaTeX, Typst, reStructuredText, Org, AsciiDoc, MediaWiki, Textile, OPML, Jupyter notebooks, Word, ODT, RTF and EPUB → Word, PDF, HTML, Markdown, ODT, RTF, TXT, LaTeX, Typst, reStructuredText, Org, AsciiDoc, MediaWiki, notebook, PowerPoint. Formulas become real Word formulas, pictures are carried along, HTML results are one file without scripts. PDFs are A4 with an optional table of contents that has real page numbers and links.
- **Data** (`data.convert`): Excel, CSV, TSV, JSON, JSON Lines, YAML, TOML, XML → Excel, CSV, TSV, JSON, JSON Lines, YAML, XML, Markdown table, HTML table. Codes such as `007` and long numbers stay text; cells never become formulas.
- **Subtitles** (`subtitle.convert`): SRT, VTT, ASS ↔ each other and TXT, with a time shift and frame-rate change. Old Vietnamese files (Windows-1258) are read correctly.
- **Fonts** (`font.convert`): TTF, OTF, WOFF, WOFF2, TTC → web fonts or desktop fonts, optionally reduced to Latin and Vietnamese letters. Every letter is compared with the original.
- **Archives** (`archive.convert`, `archive.pack`): ZIP, 7z, RAR, TAR (gz, bz2, xz), CAB, ISO → ZIP or TAR; pack any files into one archive.

More in the existing groups:

- PDF: tables to Excel, pages to PowerPoint (as pictures), pages to WebP, TIFF and SVG.
- Images: read PSD, TGA, PCX, PPM, ICO, ICNS, JPEG 2000 and others; write ICO, ICNS, JPEG 2000, TGA, PPM, QOI; animations can stay animated (GIF ↔ WebP).
- Video and audio: AVI, WMV, FLV, MPG, TS, 3GP; AAC, ALAC, AIFF, WMA, AC3; pictures from a video; subtitles from a video; animated WebP.
- Ebooks: LIT, LRF and Palm books in both directions, RTF and zipped HTML as results; comics (CBZ, CBR) to PDF.
- Office: files with macros and templates (docm, dotx, xlsm, pptm, potx…) are accepted. Macros are never run.

Fixed:

- Office to PDF no longer waits for minutes when the computer has a network printer that cannot be reached.
- A Palm book was mistaken for a Kindle book.

New setting `KONVERT_BSDTAR_CMD`; the worker image and CI install `libarchive-tools`. New Python packages: PyYAML, lxml (both were already installed through others) and Brotli.

## 0.12.0 — Sign in with Google

- **Sign in with Google** (optional to set up, see README): files and jobs belong to the account, on every browser it is used in. `KONVERT_LOGIN_REQUIRED` and `KONVERT_ALLOWED_EMAILS` (addresses and `@domains`) decide who may use the server; the list also applies to people already signed in.
- New tables `users` and `login_sessions` (migration 0002, applied at start).
- Cookies are marked Secure when `KONVERT_PUBLIC_URL` is https.
- When Redis is unreachable, the rate limiter no longer makes every request wait for the connection to fail.

## 0.11.0 — DWG and locked-in jobs

- CAD: **DWG input** for the PDF/PNG/SVG conversion, and a new operation **DWG to DXF**. DWG is read by the ODA File Converter when the administrator installed it, otherwise by GNU LibreDWG 0.15, which is built into the worker image. The report names the reader and says when it reported problems. Tested on DWG/DXF pairs of the same drawing, versions R14 to 2018.
- **Every job runs in its own process.** On Linux that process locks itself in with Landlock: it can read its input files, write to its own job folder and nothing else (no other users' files, no database, no Redis or other TCP connection), and so can every engine it starts. Previews are locked in the same way. `KONVERT_JOB_ISOLATION` = `auto` (default), `required` or `off`; `python -m core.sandbox` tells whether a machine supports it.
- Cancelling a job now also stops the engine it had started (Linux).
- CAD: text in old Vietnamese fonts (TCVN3 `.Vn*`, VNI-Windows) is converted to Unicode before drawing (option "Convert old Vietnamese fonts", on by default). Test: converted text draws pixel-identical to real Unicode text.

## 0.10.0 — Hardening

- Previews (PDF page thumbnails, picture and SVG previews) are now rendered in a **separate child process** with a time limit and, on Linux, memory and CPU limits (`KONVERT_PREVIEW_TIMEOUT`, `KONVERT_PREVIEW_MEMORY_MB`). A hostile file can no longer hang or exhaust the API process through the renderer. Error messages never contain server paths.
- **Zip-bomb check** on every upload that is a zip (Office, ODF, EPUB, plain zip): entry count, total expanded size (`KONVERT_MAX_UNZIPPED_BYTES`, `KONVERT_MAX_ZIP_ENTRIES`) and absurd compression of large entries are refused with a clear message, and the stored file is deleted.
- API responses carry `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`. The interactive API docs (`/docs`, `/openapi.json`) are only on when debug plugins are enabled.
- CI: a non-blocking dependency audit job (`pip-audit`, `pnpm audit`).
- `proc.run_limited` can cap a child's memory (Linux/macOS).

## 0.9.0 — PDF/A

- `pdf.to_pdfa`: PDF to PDF/A-2b (default), 1b or 3b for long-term archiving. Ghostscript converts (separate process, `-dSAFER`, built-in sRGB profile, Vietnamese title kept), veraPDF checks every result against the chosen level. A result that does not pass is reported as failed, not "done".
- Attachments (not in 3b) and JavaScript are removed before conversion and listed in the report. Fonts that were not embedded are named. Encrypted or damaged files are refused.
- The text of the result is compared letter by letter with the original, read through the file's own ToUnicode tables (MuPDF), as search and copy tools do. A changed letter fails the result and is named (for example "Đ became Ò"); ligatures (fi, fl) and reading order are only warnings.
- PDF/A-1b has no transparency, so Ghostscript flattens such pages into pictures; the report says the text is gone and suggests 2b.
- New settings `KONVERT_GS_CMD`, `KONVERT_VERAPDF_CMD`. The `worker` image and CI install Ghostscript, Java and veraPDF (checksum-pinned, `docker/install-verapdf.sh`).

## 0.8.0 — Local AI: background removal

- `image.remove_background`: cuts the subject out of a picture with U²-Net running on the server through ONNX Runtime (nothing is sent anywhere). Transparent PNG or a colour behind the subject; the subject's own pixels are left untouched.
- Two models: `quality` (176 MB) and `fast` (5 MB). They are **not** downloaded silently: an administrator installs them with `python -m core.adapters.matting --download` (SHA-256 pinned, discarded on mismatch). Docker: `docker compose --profile tools run --rm models`.
- The report warns when almost nothing or almost everything was kept.
- New setting `KONVERT_MODELS_DIR`. CI installs the models (cached) and runs the tests against them.

## 0.7.0 — Ebooks

- `ebook.convert` (Calibre): EPUB, MOBI, AZW3, FB2, DOCX and TXT to EPUB, MOBI, AZW3, FB2, DOCX, TXT or PDF. The result is compared word by word with the original and the title is checked.
- `ebook.from_document` (Pandoc): Word, OpenDocument, RTF, Markdown or HTML to EPUB 3 with title, author, language, table of contents, chapters and an optional cover picture (a second file).
- Old Vietnamese text files (Windows-1258) are read and cleaned to normal UTF-8 first.
- Pandoc runs with `--sandbox`; Markdown and HTML are rebuilt from a cleaned syntax tree (no raw HTML, no `onclick`-style attributes, no `javascript:` links). Calibre runs with its own throw-away settings folder and is not given HTML.
- Detection: MOBI/AZW3 and FB2. New settings `KONVERT_CALIBRE_CMD`, `KONVERT_PANDOC_CMD`. Calibre and Pandoc added to the `worker` image and to CI.

## 0.6.0 — CAD (DXF)

- Operation `cad.dxf_convert`: DXF model space to PDF (vector), PNG or SVG, fitted to the paper or at a fixed scale (1:1 to 1:1000) on A4-A0 or a page sized to the drawing. Output lengths are measured in the tests.
- Works around an ezdxf rounding that made scaled pages up to about 0.1 % short.
- Refuses to crop; asks for the unit when the file has none; never opens image files named in a drawing.
- Warns about characters without a glyph, TCVN3/VNI fonts, xrefs, paper space layouts and entities that were not drawn.
- New dependency: `ezdxf` (MIT).
- OCR warns when a scan is too coarse (under 140 DPI and few pixels) to be read reliably.
- Debug plugins are now off by default in `docker-compose.yml` and `.env.example`.
- CI installs LibreOffice, so the Office tests run there.
- Web: "by KUVKO" footer with the official KUVKO symbol (brand v1.0.0, `apps/web/public/brand/`) and the KUVKO colour variables. KONVERT keeps its own name and favicon.

## 0.5.0 — Phase 4: Media

- Operations: `media.convert_video` (MP4, MKV, WebM, MOV; streams copied when possible), `media.convert_audio` (MP3, M4A, WAV, FLAC, OGG, Opus; also extracts sound from video), `media.trim`, `media.compress` (with downscaling; never returns a bigger file), `media.to_gif`.
- `core/adapters/ffmpeg.py`: local files and real containers only, time limit, progress.
- Detection: MKV, WebM, AVI, M4A, MOV, MP3 and AAC without tags; usual extensions that share a container are no longer reported as mismatched.
- Fidelity report: duration, picture size, frame rate, tracks, channel down-mix, lost 10-bit/HDR.
- FFmpeg added to the `worker` image and to CI. New settings `KONVERT_FFMPEG_CMD`, `KONVERT_FFPROBE_CMD`.

## 0.4.0 — Phase 3: OCR

- Operations: `ocr.pdf` (scan → searchable PDF; the page pictures are not re-encoded), `ocr.images_to_pdf` (photos/scans → searchable PDF), `ocr.to_text` (PDF/image → TXT, NFC). Languages `vie`, `eng`, `vie+eng`.
- Own pipeline on Tesseract 5 + PyMuPDF (`core/adapters/tesseract.py`, `plugins/ocr/`), without OCRmyPDF or Ghostscript.
- Options: skip or redo an old invisible OCR layer, auto-rotate, render resolution.
- Fidelity report: mean confidence, low-confidence and rotated pages, whether the text layer reads back; warnings for tilted pages and for scans skipped because they carry a little real text.
- Tests compare recognised text with the source and word boxes across rotations and cropped pages. CI installs Tesseract.
- Docker: Tesseract with Vietnamese model in the `worker` image. New settings `KONVERT_TESSERACT_CMD`, `KONVERT_TESSDATA_DIR`, `KONVERT_OCR_WORKERS`.
- Fixed while building: the OCR text layer was upside down on pages rotated 90/270 degrees and shifted on rotated cropped pages; queued pages kept running after a failure or timeout.
- Fixed from earlier phases: image stamps were misplaced, or off the page, on rotated pages with an offset CropBox; engine timeouts crashed on Windows; tests needed Linux font paths.

## 0.3.0 — Phase 2: Office and images

- Office: `office.to_pdf` (docx/xlsx/pptx/odt/ods/odp/rtf/txt/csv → PDF) and `office.convert` (Office ↔ Office, ODF, RTF, HTML, TXT, CSV) through LibreOffice (`core/adapters/soffice.py`: per-job profile, macros off, process-group timeout, Cambria→Liberation Serif for Vietnamese). `pdf.to_docx` (pdf2docx) and `pdf.to_text` (txt/html).
- Images: `image.convert` (PNG, JPG, WebP, AVIF, HEIC, TIFF, BMP, GIF; SVG → PNG; multi-page TIFF/GIF split into frames), rotate, flip, crop, resize, brightness/contrast/saturation, compress, remove EXIF/GPS (lossless for JPEG), straighten document photos (rotation + perspective, `core/adapters/scan.py`), images → PDF (HEIC/AVIF/TIFF pages included).
- Batch: operations marked `per_file` run once per input file; several results download as a ZIP. Errors name the failing file. Output names stay unique.
- API: `GET /api/files/{id}/preview?w=` (image and PDF thumbnails); detection for AVIF, HEIC, ODF, RTF, SVG; image pixel cap.
- UI: thumbnails in the file list, colour picker for `format: color` parameters, batch hint.
- Fidelity: Office → PDF reports page count, fonts and the share of source words missing from the PDF; image ops report size/difference; compress never returns a larger file.
- Docker: LibreOffice and fonts are added to the `worker` image only; worker gets `HOME=/tmp` and 3 GB.
- Deferred and documented: background removal (needs a model download).
- Fixed while building: Caladea lacked Vietnamese glyphs; perspective flattening produced a wrong aspect ratio (now estimated from the camera model); SVG size used point units instead of CSS pixels.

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
