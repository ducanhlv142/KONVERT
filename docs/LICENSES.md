# Licenses of engines

KONVERT itself is yours to license. Several planned engines are copyleft or have their own terms; review before any commercial use or hosted offering.

| Engine | Planned use | License | Note |
|---|---|---|---|
| UniKey (`ukengine/data.cpp`) | Source of the TCVN3 / VNI-Windows code values in `plugins/cad/legacy_vn_tables.py` | GPL-2.0-or-later | No UniKey code is included or run; the table was generated from its byte values into a different form. Whether that needs GPL terms is a legal question that has not been reviewed: check before a closed-source release, or rebuild the table from the TCVN 5712 / VNI documentation. |
| Ghostscript | PDF/A (Phase 6) | AGPL-3.0 (commercial available) | Separate process, worker image only. Not used for ordinary PDF compression since Phase 1 (it broke Vietnamese text there); PDF/A output is checked for text loss. Network use of an AGPL program may carry source-offer duties: review before a hosted offering. |
| veraPDF | PDF/A validation | GPL-3.0 or MPL-2.0 (dual) | Separate process, worker image only, checksum-pinned installer. Needs Java (OpenJDK, GPL-2.0 with Classpath exception). |
| pikepdf / qpdf | Merge, split, encrypt, lossless compress | MPL-2.0 / Apache-2.0 | In use since Phase 1. |
| PyMuPDF | Thumbnails, watermark, page numbers, stamps, image→PDF, lossy compress | AGPL-3.0 | In use since Phase 1; replaceable through `core/adapters/mupdf.py`. |
| LibreOffice (Writer, Calc, Impress, Draw) | Office → PDF / Office ↔ Office, drawings, Apple and WordPerfect files | MPL-2.0 (some bundled parts LGPL) | In use since Phase 2, run as a separate process in the worker image only. Drawings and Apple files are read by libcdr, libvisio, libmspub, libpagemaker, libetonyek, libwpd and libwpg (MPL-2.0, some also LGPL). |
| Sample files in `tests/samples` | Tests only | MPL-2.0 (LibreOffice) / Apache-2.0 (Apache Tika) | Not part of the images. The list is in `tests/samples/README.md`. |
| pdf2docx | PDF → DOCX | GPL-3.0 | Used as a library. Fine for self-hosting; a hosted or redistributed product must comply with the GPL or swap this engine (it sits behind `plugins/pdf/export.py`). |
| Pillow, pillow-heif (libheif, libde265, x265 in the wheels) | Image conversion, HEIC/AVIF | HPND / BSD-3 / LGPL-3.0; bundled x265 is GPL-2.0 | The HEIC encoder wheel contents decide the obligations: re-check when redistributing. |
| OpenCV (headless), NumPy | Document straightening | Apache-2.0 / BSD | Wheels bundle LGPL FFmpeg parts not used by KONVERT. |
| ONNX Runtime (with protobuf, flatbuffers) | Running AI models | MIT / BSD-3 | Python package. |
| U²-Net model files (`u2net.onnx`, `u2netp.onnx`) | Background removal | Apache-2.0 | Not in the repository or the image; installed by an administrator. Originally from the U²-Net authors; the ONNX files come from the rembg project's release page. |
| ezdxf (with fontTools, pyparsing) | DXF reading and drawing | MIT | Python packages. |
| python-docx, openpyxl, python-pptx | Reading Office files (fidelity checks) | MIT | |
| Tesseract 5 + `vie`, `eng`, `osd` models | OCR (Phase 3) | Apache-2.0 | Run as a separate process per page, worker image only (Debian packages; models come from tessdata_fast). |
| Fonts: Liberation 2, Carlito, DejaVu | Office rendering, watermarks | OFL-1.1 / Bitstream Vera-derived | Installed from Debian packages in the images. |
| ODA File Converter | DWG → DXF (optional) | Proprietary, free with restrictions | Not in the image and cannot be redistributed; the administrator installs it and must check that ODA's terms allow the intended (commercial) use. |
| LibreDWG 0.15 | DWG → DXF | GPL-3.0-or-later | Separate process (`dwg2dxf`), built from the pinned source release into the worker image. Distributing the image means offering its source. |
| FFmpeg (Debian package, with x264, x265, libvpx, LAME, Opus) | Media (Phase 4) | GPL-2.0-or-later as built by Debian | Separate process, worker image only. Redistributing the image carries GPL obligations. |
| Calibre (Debian `calibre`) | Ebooks | GPL-3.0 | Separate process, worker image only. Redistributing the image carries GPL obligations. |
| libarchive (`bsdtar`) | Reading 7z, RAR, CAB, ISO | BSD-2-Clause | Separate process, worker image only (Debian `libarchive-tools`). Its RAR reader is its own code, not UnRAR. |
| PyYAML, lxml, Brotli | Data files, XML, WOFF2 | MIT / BSD-3-Clause / MIT | Python packages. fontTools (MIT, see ezdxf) converts the fonts. |
| Pandoc (official package, 3.15) | Ebooks, documents as text | GPL-2.0-or-later | Separate process, worker image only. |

Fine for personal use and self-hosting. Re-check before shipping a product.
