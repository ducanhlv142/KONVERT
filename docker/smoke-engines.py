"""Run inside the worker container: every engine must work while locked in (see core/isolation.py)."""

import shutil
import sys
import tempfile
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
shutil.rmtree(root)
sys.exit(0)
