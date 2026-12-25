"""Run inside the worker container: the engines must work while locked in (see core/isolation.py).

The DWG file and the archive of tests/samples are given by their paths. Not covered: background removal, which needs the model files.
"""

import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import docx
import ezdxf
import pymupdf
from PIL import Image, ImageDraw, ImageFont

from core.config import get_settings
from core.isolation import run
from core.registry import JobContext, load_plugins

assert get_settings().job_isolation == "required"
root = Path(tempfile.mkdtemp())
registry = load_plugins()


def job(op: str, source: Path, params: dict) -> Path:
    folder = Path(tempfile.mkdtemp(dir=root))
    ctx = JobContext("smoke", folder / "out" / ".work", folder / "out")
    try:
        outputs, report = run(registry, op, [source], params, ctx)
    except Exception as exc:
        print(f"FAILED {op} {params}: {type(exc).__name__}: {exc}")
        raise SystemExit(1) from exc
    print(f"ok {op} -> {outputs[0].name} ({outputs[0].stat().st_size} bytes) {report.warnings}")
    return outputs[0]


text = "Cộng hòa xã hội chủ nghĩa Việt Nam"
document = docx.Document()
document.add_heading(text)
document.add_paragraph(text)
document.save(root / "a.docx")
pdf = job("office.to_pdf", root / "a.docx", {})
assert "Việt Nam" in pymupdf.open(pdf)[0].get_text()
job("pdf.to_pdfa", pdf, {})
epub = job("ebook.from_document", root / "a.docx", {})
job("ebook.convert", epub, {"target": "pdf"})

picture = Image.new("RGB", (1600, 400), "white")
font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 60)
ImageDraw.Draw(picture).text((60, 150), text, "black", font)
picture.save(root / "scan.png", dpi=(300, 300))
job("ocr.to_text", root / "scan.png", {})
picture.save(root / "tone.webp")
job("image.convert", root / "tone.webp", {"target": "jpg"})

drawing = ezdxf.new("R2000", setup=True)
drawing.modelspace().add_line((0, 0), (100, 50))
drawing.modelspace().add_text(text, height=5)
drawing.saveas(root / "a.dxf")
job("cad.dxf_convert", root / "a.dxf", {})
converted = job("cad.dwg_to_dxf", Path(sys.argv[1]), {})
assert len(ezdxf.readfile(converted).modelspace()) > 0
job("cad.dxf_convert", Path(sys.argv[1]), {})

clip = root / "a.mp4"
subprocess.run(  # noqa: S603
    ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=d=1:s=160x120", str(clip)],  # noqa: S607
    check=True,
)
job("media.to_gif", clip, {})
job("media.convert_video", clip, {"target": "avi"})

note = f"# {text}\n\n| a | b |\n|---|---|\n| Phở | 12 |\n\nCông thức $E = mc^2$.\n"
(root / "a.md").write_text(note, "utf-8")
made = job("markup.convert", root / "a.md", {"target": "pdf", "toc": True})
page = pymupdf.open(made)[0].get_text()
assert "Mục lục" in page and "Phở" in page
job("markup.convert", root / "a.md", {"target": "pptx"})
job("pdf.to_images", made, {"format": "svg"})
job("pdf.to_pptx", made, {})
job("ebook.convert", epub, {"target": "pdb"})
(root / "a.csv").write_text("tên,số\nPhở,12\n", "utf-8")
job("data.convert", root / "a.csv", {"target": "xlsx"})
font_file = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
job("font.convert", font_file, {"target": "woff2"})
subprocess.run(  # noqa: S603
    ["bsdtar", "-a", "-cf", str(root / "a.7z"), "-C", str(root), "a.md", "a.csv"],  # noqa: S607
    check=True,
)
job("archive.convert", root / "a.7z", {"target": "zip"})
# Debian splits LibreOffice into packages: these show that the import filters are in the image.
zipfile.ZipFile(sys.argv[2]).extractall(root / "samples")
for name in ("corel.cdr", "visio.vsd", "publisher.pub", "pagemaker.pmd"):
    sheet = pymupdf.open(job("drawing.convert", root / "samples" / name, {"target": "pdf"}))[0]
    assert sheet.get_text().strip() or len(sheet.get_drawings()) > 1, name
for name in ("apple 2013.pages", "apple 2013.numbers", "apple 2018.key", "letter.wpd"):
    sheet = pymupdf.open(job("office.to_pdf", root / "samples" / name, {}))[0]
    assert sheet.get_text().strip(), name
shutil.rmtree(root)
sys.exit(0)
