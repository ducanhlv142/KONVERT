# Limitations

Known gaps. Anything we cannot do at high quality is listed here rather than hidden.

## Web page (0.15)

- Checked in Chrome only, in both languages and themes, on wide, tablet-sized and phone-sized windows. Firefox, Safari, real phones and screen readers have not been tried.
- **Looking at a result:** PDFs show their first page, texts their first 6 KB. Word, Excel, PowerPoint, ebooks, fonts and archives cannot be shown, and neither can AVI, MKV, WMV, AC3 and other media that browsers do not play. Pictures come smaller than they are, so judge sharpness in the downloaded file.
- **Pictures of files and results take one to three seconds** the first time (longer on a busy machine), because each one is drawn by a process of its own.
- **Vietnamese messages:** the sentence is translated, but technical details inside it (names of drawing elements, a reason in brackets) stay as the server or the engine words them.
- The list of recent results shows the newest 50 jobs.

## Drawings, Apple files, contacts, calendars (0.15)

- **Tried on few files.** One or two samples of each program, from the test files of LibreOffice and Apache Tika, plus files written by the tests. No real customer file of CorelDRAW, Visio or Publisher has been tried.
- **Drawings are read by LibreOffice's import filters,** which know the formats from study, not from the makers. Gradients, effects, lenses and newer features can look different or be missing. Only Visio 2013 and later and OpenDocument drawings have their words compared with the original; for the others the report says only how many pages there are and whether they are empty. **Always look at the result.**
- **Fonts that the server lacks are replaced,** which moves text. CorelDRAW files with old Vietnamese fonts (VNI, TCVN3) show wrong letters: convert the text to curves in CorelDRAW first.
- **Not offered:** Adobe Illustrator, InDesign, EPS, Sketch, Figma and Affinity files, and writing any of the formats above except SVG and PDF. (An AI file saved with “PDF compatible”, the default, is taken as the PDF that it contains.)
- **Pages, Numbers and Keynote** are read, never written. Charts are lost (the report counts them). Without a PDF inside, the layout is LibreOffice's and differs from Apple's; some old Pages files work only through that PDF.
- **Damaged Office files:** LibreOffice repairs what it can without telling. The report warns when the words of a DOCX, XLSX or PPTX could not be read for the comparison; for older formats nothing is compared.
- **Contacts:** photos are left out when turning VCF into a table (the report counts them), as are fields that have no column. Splitting a Vietnamese name into family, middle and given name follows the usual order and can be wrong for foreign names.
- **Calendars:** reminders are left out (the report counts them); guests without an e-mail address and fields that have no column are left out and named. A repeated event is one row with its rule, not one row per date. Time zones that are not known keep their times as written.

## More formats (0.13)

- **Documents as text** keep words and structure, not the look: fonts, colours, columns and page layout of a Word, ODT or RTF source are lost on the way to Markdown, LaTeX and so on. To keep the look use Office to PDF.
- **LaTeX** sources: Pandoc understands common commands and simple `\newcommand`s; packages that draw (TikZ), bibliographies and `\input` files are not processed. The LaTeX we write was read back, but never compiled with a TeX system.
- **Typst** sources: Pandoc runs only a part of the language. Links, formulas and inline code that it misses are counted and reported; other content produced by functions can be missing without a notice.
- **Pictures that a document only points to** (web addresses, files next to it) are not included; the report counts them. Notebooks lose footnotes; interactive notebook output is dropped.
- **PowerPoint from a document** is Pandoc's plain layout: a long section can run over the bottom of a slide.
- **Word files with a table of contents** ask to update it when opened; the list is empty until then. (PDFs have it filled in.)
- **Data:** numbers in CSV files are guessed. `1.500` is ambiguous (one and a half, or fifteen hundred) and stays text, like codes with leading zeros and numbers over 15 digits. Excel dates become ISO text; number formats, colours, charts and formulas are not carried over (the saved results are). Nested JSON, YAML or XML becomes columns with dots, or JSON inside a cell when it does not fit a table. XML text between elements is joined.
- **PDF tables to Excel** finds tables with drawn borders; the option for tables without borders guesses columns from gaps and often needs corrections. Merged cells are not rebuilt. Scans need OCR first.
- **PDF to PowerPoint** makes one picture per page. Nothing in it can be edited.
- **PSD** files are read as the merged picture Photoshop stores; layers are ignored, and a file saved without "maximise compatibility" may be blank. **RAW photos** and **EPS** are not supported. **ICNS and ICO** hold a square picture: others get transparent borders.
- **Video:** AVI, WMV, FLV and MPG always lose some quality because the picture is re-encoded with older codecs. Not tried: camcorder files (MTS), APE and AMR sound, picture subtitles (they need OCR).
- **Subtitles:** colours, positions and effects are kept only from ASS to ASS; otherwise the report counts what was dropped.
- **Fonts:** hinting instructions stay, but bitmap and Type 1 fonts are not supported, and OTF is not turned into TTF (that would change the curves). The report says when the font itself forbids embedding; whether you may convert a font is a matter of its licence.
- **Archives:** RAR and CAB were tried only on the few small samples of the libarchive project (RAR 4 and 5, Unicode names, a protected file), CBR not at all; password-protected archives are refused; links and special files inside are skipped and counted. Results are ZIP or TAR only. RAR files with rare compression methods may not open.
- **LIT, LRF and Palm books** were tested only on files Calibre wrote itself. Palm books are written by KONVERT itself (the Calibre 7 of Ubuntu fails there) as uncompressed text, and cannot store their full Vietnamese title (31 plain letters).

## KONVERT.bat (one computer)

- **It installs nothing.** Python, Node, the libraries and the conversion programs must be there; the window says what is missing. Programs and data without an installer can be put into the folder `engines` (`libredwg-*`, `verapdf`, `tessdata`, `models`). Only DWG disappears from the page when its reader is missing; tools that need another missing program are still shown and fail with a message.
- **No lock and no memory cap on Windows** (see Hardening): jobs have their own process, but a hijacked converter has the rights of the person who started it. Only convert files you would also open yourself.
- **Ports 3000 and 8000 are fixed.** If another program uses one of them, KONVERT says so and does not start.
- **Two jobs run at the same time;** more wait. Jobs that were running when the window was closed are shown as failed at the next start.
- Tried on one Windows 11 machine with Python 3.14 and Node 22+. On macOS and Linux `python -m apps.local` was not tried by hand.

## Hardening (Phase 7)

- **Jobs and previews are locked in with Landlock, which is not a virtual machine.** A hijacked converter cannot read other users' files, the database or Redis, but it still talks to the same Linux kernel, so a kernel bug could be an exit. UDP is not blocked by Landlock (the worker's network has no internet). `/dev/shm` is shared between jobs, and a job may create sockets in `/tmp` (LibreOffice needs one there; the worker removes old ones) but not read, write or delete files there.
- **Only on Linux with Landlock** (kernel 5.13 or newer; TCP is blocked from 6.7). Elsewhere, with the default `auto`, jobs still get their own process but are not locked in, and the only notice is `python -m core.sandbox`. Set `KONVERT_JOB_ISOLATION=required` on a server to refuse jobs instead. On Windows (development) there is no lock and no memory cap. Docker Desktop has not been tried.
- **gVisor was considered and not used:** as far as we know it keeps file locks inside its sandbox, and the API and the worker share one SQLite file, so the database could be damaged.
- **Each job starts a new Python process,** which adds start-up time (several seconds on our Windows machine; not measured on a server).
- **The zip check trusts the sizes in the archive's directory.** A file that lies about them is stopped by Python's `zipfile`, but LibreOffice and Calibre parse archives themselves and may expand more than declared. The job time limit, the container memory limit and the worker's `mem_limit` are the second line.
- **Only zip-based files are checked at upload.** Other archives (gzip, 7z, rar) are checked entry by entry while they are converted; archives inside archives are not opened; PDFs and images rely on page and pixel caps.
- **Passwords for protect/unlock** still pass briefly through Redis and SQLite (see Phase 1).
- **Known advisory, no fix yet (2026-12-22):** the CI audit reports Pillow 13.0.0 for CVE-2026-137940 (integer overflow in `ImageMath`, CVSS about 5). 13.0.0 was the newest release on PyPI at the time, so there was nothing to upgrade to. KONVERT never calls `ImageMath` (checked by search), so the code path is not reachable; upgrade Pillow when 13.1 or later is out. The JavaScript audit found two moderate PostCSS advisories (pulled in by `next`, which pins 8.4.31); fixed by a pnpm override to 8.5.23 or later (`pnpm-workspace.yaml`), after which `pnpm audit --prod` reports nothing. On Windows without developer mode `next build` still compiles but fails to copy the `standalone` output (EPERM on symlinks); Linux/CI is unaffected.
- **Dependency audit is advisory.** The CI job reports known vulnerabilities but never blocks a merge; someone has to read it.
- **Accounts are Google only, and off until configured.** Without `KONVERT_GOOGLE_CLIENT_ID` and `KONVERT_GOOGLE_CLIENT_SECRET`, anyone who can reach the service can use it. With them, an empty `KONVERT_ALLOWED_EMAILS` lets in every Google account.
- **Signing in has not been tried with a real Google account:** that needs a client id only the owner of the project can create. Tests replace Google's answer; CI checks that the redirect leaves for Google and that Google's real token endpoint is reached (and refuses the test's made-up code).
- **What is stored about a user:** Google's account id, address, name, picture address and sign-in time, until someone deletes the row; there is no button for that yet. Files and results are still deleted after the TTL. No per-user quotas, no administrator page, no "sign out everywhere".
- **Not measured:** behaviour under real concurrent load, and background removal inside the containers (the CI container test runs Office, PDF/A, ebook, OCR, picture, CAD, DWG and media jobs and a preview while locked in, but has no model files).

## PDF/A

- **Ghostscript rewrites the whole file.** Pages look the same (a page of an ordinary Vietnamese test PDF differed from the original by under 0.001 % in pixel values), but fonts are re-subset, images may be recompressed, and file size changes (1.5 MB became 1.4 MB for one paper, 0.37 MB stayed 0.37 MB for a scan).
- **A PDF that already shows missing-glyph boxes cannot become PDF/A.** PDF/A forbids references to the `.notdef` glyph, and Ghostscript cannot repair them. Seen with DejaVu Sans Mono, which lacks many Vietnamese letters (ẵ, ố, ồ, ễ and others): the report fails with veraPDF's rule 6.2.11.8. Use a font with full Vietnamese coverage when making the source file.
- **Fonts that were not embedded are replaced by similar ones.** The report names them. Check the look of such files, especially with Vietnamese text.
- **PDF/A-1b flattens transparency into pictures.** The text on those pages can no longer be selected or searched (the report fails the check and says so); use 2b or 3b.
- **Ghostscript can write wrong letters into the copy/search table of some fonts.** Found while testing: when a *simple* (8-bit) TrueType font from DejaVu or Liberation is converted, Ă ă Đ đ Ĩ ĩ are stored so that copying or searching gives other letters (Đ becomes Ò). The pages still look right and the file passes veraPDF, so only the letter-by-letter text check catches it: the report fails and names the letters. Not seen with Arial, Times New Roman, Courier New, Calibri, Tahoma, Verdana, Segoe UI or Consolas, nor with real LibreOffice output (embedded CID fonts) in Liberation, DejaVu and Arial: all Vietnamese letters survived there. Reproduced with Ghostscript 10.02 (Ubuntu) and 10.08.1 (Windows). Files from other producers that use such fonts may fail the same way.
- **Other text differences are only warnings.** Ligatures (fi, fl) become single characters, so searching "figure" may miss them; reading order of subscripts can change; some monospace fonts copy with odd spacing.
- **Removed on purpose:** JavaScript, and attachments except in 3b (in 3b they are kept, but Ghostscript writes them without the MIME type that PDF/A-3 requires, so veraPDF fails the result and the report says so: a PDF/A-3b with attachments is not produced reliably). Forms and annotations are kept only as far as the standard allows.
- **Only "b" (basic) conformance.** Level "a" (tagged, accessible) is not produced: Ghostscript does not create the structure tags it needs.
- **Validated with veraPDF 1.30.4.** If veraPDF is missing on the server, the result is reported as not verified. Other validators may disagree on edge cases.
- **Tested here on Windows with Ghostscript 10.08.1.** The Docker image and CI use Debian/Ubuntu packages of Ghostscript; the image build was not run locally (no Docker daemon on the development machine).

## Local AI (background removal)

- **Measured on three public photos and one generated test picture.** A red apple and a cat lying on straw were cut out cleanly (both models, shadows on the ground also removed). A blurred close-up of a cat was not: `quality` removed a paw held in the blurred foreground and part of the fur edge; `fast` kept some of the blue background and made fur semi-transparent, so a green fill showed through. Expect this on out-of-focus foregrounds, glass, smoke, hair against similar colours and several overlapping subjects. Always look at the result.
- **One subject is assumed.** The model picks what looks like the most salient object; it cannot be told which one to keep.
- **Soft edges.** The mask is a 320×320 prediction scaled up, so edges are soft rather than pixel-exact, and the subject's colours are not cleaned of the old background (a faint halo is possible on a different background).
- **The report cannot judge quality.** It only warns when under 1 % or over 97 % of the picture is kept.
- **CPU only**, about 1-2 s for a 1 MP picture on a desktop (quality model); large photos are slower. No GPU path.
- **Models are installed by an administrator**, never fetched during a job. Without them the operation fails with a message saying so. The Docker `worker` has no internet; use the `models` helper service once.
- **Not done in this phase:** other AI operations (upscaling, translation, summaries, document Q&A). They need either large models or an external service and would send files out, so they were left out on purpose.

## Ebooks

- **Tested on generated books and one real public book** (Truyện Kiều from Wikisource, 4.4 MB EPUB, Vietnamese): all six target formats kept 99.6 % or more of the words and the title and author. No Kindle-store or fixed-layout book was tried; comics only as generated CBZ files.
- **Layout is not preserved** between formats: Calibre re-flows the text, so fonts, page breaks and exact styling change. PDF output is re-flowed text on A4, A5 or Letter pages, not a copy of any original layout. Check it on a real device.
- **DRM-protected books are refused.** Calibre cannot read them and we do not try to remove DRM.
- **PDF is not an input.** Converting a PDF into a reflowable book works poorly; use PDF to Word or OCR first.
- **MOBI** output is the old Kindle format and drops embedded fonts and modern styling (our real book shrank from 4.5 MB in AZW3 to 0.15 MB because its four embedded fonts were removed; the cover picture stayed). **AZW3** keeps them and is the one to use for Kindles.
- **Windows:** Calibre fails on long folder paths (about 260 characters). The server's Linux image is not affected.
- **From a document:** the cover is a second file (JPEG or PNG). Markdown uses GitHub-style syntax (tables yes, footnotes no). Pictures that an HTML or Markdown file only points to are not included; pictures inside Word files are. The title of a Word file is read from its properties; the document's language is set from the form, not detected.
- **Links** are cleaned of `javascript:` targets, but the book is otherwise Pandoc's output and has not been checked with an EPUB validator such as EPUBCheck.
- **Docker:** the image installs Debian's `calibre` and the official Pandoc 3.15 package (Debian's Pandoc fails under `--sandbox` because its data files are outside the program; checksum pinned for amd64 and arm64) and runs `--version` at build time. PDF output needs Calibre's browser engine; CI checks it in the worker image.

## CAD (DXF and DWG)

- **DWG is read by an external program, not by AutoCAD.** The image contains LibreDWG 0.15; it is less complete than the ODA File Converter, especially for special objects (Civil 3D, Mechanical, proxies), and it does not always notice what it skipped. The tests compare sample drawings from the LibreDWG project (R14 to 2018) with the DXF of the same drawing: type, layer, position and text of lines, arcs, circles, polylines, texts and block inserts are equal, and the number of objects of every type. Other objects (dimensions, hatches, splines, 3D, tables) are only counted, not compared in detail. For R14 the reference file has some objects broken up, so the count is compared with the 2000 version. **No DWG from a real project has been tried**.
- **The ODA File Converter path is untested.** We could not run it (it may not be redistributed and was not installed); its command line follows ODA's documented arguments. The Docker image does not contain it.
- DWG files older than R13 (1994) are not accepted or not tested, and nothing can be written back to DWG.
- **Model space only.** Paper space layouts, title blocks drawn there, viewports and plot styles (CTB/STB) are ignored.
- **The scale is exact for the geometry** (measured to 0.02 mm in the tests), but line weights and text are not checked against AutoCAD. Nothing has been compared with AutoCAD output at all.
- **Fonts:** SHX fonts are replaced by system fonts, so text width and position of text can differ. Characters no font covers (for example Chinese in our manual test) become boxes and are reported. **TCVN3 and VNI text** (`.VnArial`, `VNI-Times` ...) is converted to Unicode by default (`convert_vietnamese_fonts`), and the report says how many texts were converted. Tables come from the UniKey sources and match well-known words, and converted text draws pixel-identical to real Unicode text in our test, but **no real old DXF from a Vietnamese office was available**, so it is untested on real files. Known gaps: capital tonal letters are read as capitals only when the font name ends in `H` (`.VnTimeH`), which is a naming convention, not a rule; a dimension whose drawn text block is missing from the file is not converted; other VNI/TCVN3 variants (VPS, VNI-Mac, BK HCM) are not handled; the converted text is drawn with Arial or a substitute, so widths differ from the original font.
- **Text in the PDF is drawn as outlines:** it cannot be selected or searched.
- **Hatches follow the boundary stored in the file.** In a public sample, two non-associative hatches did not line up with the curves drawn next to them because the stored boundaries differ; we kept the file's data and give no warning.
- **Pictures** (IMAGE entities) are empty frames on purpose; xrefs are not loaded.
- Tested on generated drawings and two small public samples; no real architectural or mechanical drawing set yet. Very large drawings are limited only by the job time limit.

## Phase 4 (Media)

- **Tested on generated clips only** (test pattern and sine tone). Real phone, camera and screen-recorder files (variable frame rate, HDR, unusual codecs) are not in the test set.
- **Re-encoding loses some quality.** Conversion copies the streams when the target format can hold them; otherwise H.264 (CRF 18/23/28), VP9 or AAC 192 kbit/s is used. Compression always re-encodes the picture and keeps compatible sound untouched.
- **HDR and 10-bit video become 8-bit** when re-encoded, without tone mapping: colours can look flat. The report warns.
- **What is not carried over:** only the first video track; bitmap subtitles (PGS, DVD); attachments and fonts in MKV; cover art when extracting, converting or trimming audio. Audio conversion keeps the first audio track only.
- **Trim:** *fast* mode cuts at key frames, so the result can start a few seconds early. FLAC is re-encoded (lossless), Vorbis is re-encoded at high quality unless *fast* is chosen; other audio is copied.
- **Speed and limits:** there is no hardware acceleration. A job stops after `KONVERT_JOB_TIME_LIMIT` (600 s), so long or large videos can fail; we have not measured how long. Uploads are limited to 1 GB.
- **Security:** only local files and ordinary containers are opened (no HLS, DASH or concat playlists). FFmpeg itself is a large attack surface and runs with container-level isolation only.
- **No preview** of video or audio in the UI. The fidelity report compares duration, size, frame rate and tracks, not picture quality.

## Phase 3 (OCR)

- **Real scans are much worse than the tests.** The automated tests draw Vietnamese text into clean images. One manual check used a public 1974 typewritten decree scanned at about 100 DPI: only 20-39 % of page 1's words (compared with a hand-typed copy) came out exactly right, while Tesseract reported about 67 % confidence; forcing 200-400 DPI did not fix it. The report now warns about scans under 140 DPI with few pixels. Good 300 DPI office scans and phone photos are still unmeasured. **Handwriting, stamps over text, tables and multi-column layouts are untested.** Always proofread names, numbers and dates.
- **Tilted pages are not deskewed.** In our measurements (12 pt text, 300 dpi) up to 3 degrees reads correctly; at 5 degrees words are wrong or out of order and at 10 degrees nothing is found, while Tesseract can still report over 90 % confidence. The report warns above 3.5 degrees (estimate searched up to 15 degrees). Photos can be fixed first with *Straighten document photo*; scanned PDFs have no deskew step yet.
- **A page with any visible text is never OCR'd**, in both `skip` and `redo` mode, so that nothing is duplicated. A scan carrying a digital-signature stamp, header or page number therefore stays unsearchable. The report warns when such a page looks like a scan (large picture, under 200 characters of text); a stamped scan with more text than that is skipped without a warning.
- **Confidence is Tesseract's own estimate**, not a measure of correctness. A page is flagged below 60 %.
- **The "read back" check** only proves the recognised words can be extracted from the PDF, not that they are right.
- **Models:** the Docker image uses Debian's `tessdata_fast` Vietnamese and English models. `tessdata_best` can be used via `KONVERT_TESSDATA_DIR` (that folder also needs `osd` for auto-rotation); we have not compared the two.
- **Auto-rotation** relies on Tesseract's orientation detection. On pages with very little text it does nothing.
- **Long documents:** a job is stopped after `KONVERT_JOB_TIME_LIMIT` (600 s). We measured about 2 s per A4 page of text with 2 workers on a 12-thread desktop, so very large scans need splitting or a higher limit. All pages are rendered to disk before recognition finishes.
- **Selection highlighting** follows Tesseract's word boxes with an invisible glyph-less font; some PDF readers highlight slightly off the printed letters.
- **TXT output** follows Tesseract's reading order; layout is not preserved. Pages are separated by a form feed.
- **In Docker** the images build and start in CI (the end-to-end job), but no test runs OCR or media operations inside the containers.

## Development on Windows

- Docker was not available locally; images are built only in CI.
- LibreOffice asks Windows for printers when it starts and waits for minutes if a network printer cannot be reached. KONVERT switches that off (`SAL_DISABLE_PRINTERLIST`, `SAL_DISABLE_DEFAULTPRINTER`).
- The API tests sometimes hang (about 1 run in 15) while closing the asyncio event loop at teardown on Windows with Python 3.14. The previous release hangs the same way. Not investigated further; CI runs on Linux.
- `next build` fails at the `standalone` output step without Developer Mode (symlinks are not permitted). Type check, lint and unit tests pass.

## Phase 2 (Office and images)

- **Background removal** is in the AI section below.
- **PDF → DOCX** uses pdf2docx. Text, fonts, images and ruled tables are rebuilt; **borderless tables, multi-column magazine layouts and complex vector art are not rebuilt faithfully**, and a scanned PDF has no text layer to convert (the job warns "run OCR first" instead of returning an empty document). Always check the result; the fidelity report only counts what it can measure.
- **Office → PDF fonts.** LibreOffice substitutes fonts it does not have. Arial, Times New Roman, Courier New and Calibri map to metric-compatible fonts (Liberation, Carlito). Cambria's metric twin Caladea has no Vietnamese glyphs for many tone-marked letters (words were split letter by letter), so the conversion profile maps Cambria to Liberation Serif. Documents in other proprietary fonts (e.g. Segoe UI, Be Vietnam Pro) fall back to DejaVu/Liberation: line breaks and page counts can differ from Word. Embed the fonts in the source file or add them to the worker image. The fidelity report compares words of the source with the PDF text and warns above 5 % missing.
- **Macros** are disabled in the LibreOffice profile (`MacroSecurityLevel` very high, links never updated) and each job runs in a fresh profile in its own process group with a timeout. This is configuration, not a sandbox, and we have no end-to-end test with a malicious macro document (an earlier attempt could not make the control macro fire, so it proved nothing and was removed).
- **Spreadsheets:** CSV export writes the first sheet only. Wide sheets are paginated by LibreOffice's print layout when exported to PDF (columns can spill to extra pages).
- **LibreOffice start-up** costs about one to three seconds per file because each job needs its own profile (isolation over speed). Large batches of Office files are therefore slow.
- **Images:** HEIC/AVIF are read and written through Pillow plugins (libheif / libavif codecs). Encoder availability depends on the wheel build; if a codec is missing the job fails with a clear message. *Convert* keeps animations between GIF and WebP (or writes one picture per frame) and splits multi-page TIFFs; the edit operations (rotate, crop, ...) refuse multi-frame files rather than silently keeping only the first frame.
- **Greys with more than 8 bits** keep all their steps only as PNG, TIFF and JPEG 2000. Other formats and “Brightness / contrast” reduce them to 256 steps. Files with 32 bits or decimals do not say which value is white: the usual limits (1, 255, 65535) are assumed, and other ranges are stretched from the darkest to the brightest value.
- **GIF** knows only visible and invisible pixels: soft edges of a transparent picture are drawn on the chosen background colour.
- **Metadata:** *Remove EXIF/GPS* edits JPEGs at byte level (pixels untouched; a minimal orientation tag is kept so the picture is not shown sideways). For PNG/WebP/TIFF the image is re-saved. Other containers (XMP in PDF, MakerNotes in RAW) are not handled; RAW photos are unsupported.
- **Straighten document photo** finds the page as the largest four-sided region and flattens it using a pinhole-camera estimate of the aspect ratio (principal point assumed at the image centre). It needs a page that contrasts with the background and whose four corners are visible; otherwise it only corrects rotation. Extreme angles or curved (book) pages are not flattened.
- **Previews** (thumbnails of pictures and PDF pages) are drawn in a process of their own, started for each one. That takes one to two seconds the first time; afterwards they come from a cache.
- The pixel cap (`KONVERT_MAX_IMAGE_PIXELS`, default 100 MP) refuses larger images instead of exhausting memory; SVGs are rasterised by MuPDF, which never loads external resources.

## Phase 1 (PDF)

- **Merge** keeps pages but drops document-level structure: bookmarks, AcroForm fields and named destinations of the inputs are not carried over. Split/extract/organize have the same limit for forms and bookmarks.
- **Lossy compression** downsamples and re-encodes raster images only (PyMuPDF `rewrite_images`). Text-only PDFs shrink only through the lossless level. We evaluated Ghostscript `pdfwrite`: it re-encoded Vietnamese text so that extraction broke ("nghĩa" → "ngh)a"), whatever flags we tried, so it is not used. Each compress job re-checks extracted text and warns if it differs.
- **Watermark / page numbers / stamps** need a Unicode TTF (DejaVu in the Docker image; `KONVERT_FONT_PATH` to override). Without one, non-ASCII text is refused rather than drawn as boxes. Stamped images are embedded as-is (JPEG/PNG), so they are not resampled; there is no opacity control for image stamps and placement is by percentage, not by dragging yet.
- **Passwords** typed for protect/unlock travel through the task queue and the job row, and are overwritten with `***` when the job ends (success, failure, cancel). They are not logged, but are briefly present in Redis and SQLite.
- Encrypted PDFs must be unlocked first; the other operations refuse them with a clear message. Owner-only restrictions (print/copy) are advisory, as in every PDF reader.
- Split by size is greedy and approximate (a single page larger than the limit still gets its own file). It re-saves repeatedly, so it is slow on very large files.
- Page rotation on pages that already carry `/Rotate` is handled for overlays (verified for 0/90/180/270), Rotated pages with an offset `CropBox` are tested for image stamps and the OCR text layer (both were misplaced and are fixed in 0.4.0); other unusual `CropBox`/`MediaBox` combinations are untested.
- Not yet in Phase 1: fill forms, redaction, metadata editing, crop, compare, edit text (later phases).

## Phase 0

- No conversion engines yet; the only operation is `_debug.echo`.
- Sandboxing: see “Hardening” above.
- Upload type checks detect the format and flag extension mismatches but do not yet block anything; zip-bomb limits arrive with the archive/Office plugins.
- Without signing in, ownership is an anonymous cookie: clearing cookies loses access to files until the TTL deletes them. Files uploaded before signing in do not move to the account.
- SQLite is shared by API and worker through a volume (WAL mode). Fine for one host; use PostgreSQL for anything bigger.
- Behind a reverse proxy, disable response buffering for `/api/jobs/*/events` (we send `X-Accel-Buffering: no`; other proxies may need their own setting).
- The Docker images are built and smoke-tested in CI; they have not been run on a real host by hand.
