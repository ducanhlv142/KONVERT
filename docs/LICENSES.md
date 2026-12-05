# Licenses of engines

KONVERT itself is yours to license. Several planned engines are copyleft or have their own terms; review before any commercial use or hosted offering.

| Engine | Planned use | License | Note |
|---|---|---|---|
| Ghostscript | PDF/A (planned, Phase 6) | AGPL-3.0 (commercial available) | Not used since Phase 1: see LIMITATIONS (it broke Vietnamese text). Not installed in the images. |
| pikepdf / qpdf | Merge, split, encrypt, lossless compress | MPL-2.0 / Apache-2.0 | In use since Phase 1. |
| PyMuPDF | Thumbnails, watermark, page numbers, stamps, image→PDF, lossy compress | AGPL-3.0 | In use since Phase 1; replaceable through `core/adapters/mupdf.py`. |
| ODA File Converter | DWG ↔ DXF | Proprietary, free with restrictions | Cannot be redistributed in an image; the user downloads it. LibreDWG (GPL-3.0) is the fallback. |
| LibreOffice, Pandoc, Calibre, FFmpeg, Tesseract, OCRmyPDF, qpdf/pikepdf, ezdxf | Various | MPL/GPL/LGPL/Apache/MIT mixes | Invoked as separate processes where possible. Check FFmpeg build flags (GPL vs LGPL). |

Fine for personal use and self-hosting. Re-check before shipping a product.
