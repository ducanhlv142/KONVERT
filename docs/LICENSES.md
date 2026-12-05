# Licenses of engines

KONVERT itself is yours to license. Several planned engines are copyleft or have their own terms; review before any commercial use or hosted offering.

| Engine | Planned use | License | Note |
|---|---|---|---|
| PyMuPDF | PDF render, text/image extraction, redaction | AGPL-3.0 (commercial available) | Network use triggers AGPL source obligations. Wrapped behind an adapter so it can be replaced (e.g. pypdfium2 + pikepdf). |
| Ghostscript | PDF compression, PDF/A | AGPL-3.0 (commercial available) | Same as above. |
| ODA File Converter | DWG ↔ DXF | Proprietary, free with restrictions | Cannot be redistributed in an image; the user downloads it. LibreDWG (GPL-3.0) is the fallback. |
| LibreOffice, Pandoc, Calibre, FFmpeg, Tesseract, OCRmyPDF, qpdf/pikepdf, ezdxf | Various | MPL/GPL/LGPL/Apache/MIT mixes | Invoked as separate processes where possible. Check FFmpeg build flags (GPL vs LGPL). |

Fine for personal use and self-hosting. Re-check before shipping a product.
