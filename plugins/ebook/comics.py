"""Comic books (CBZ, CBR: an archive of pictures) → PDF."""

from __future__ import annotations

import re
import tarfile
import zipfile
import zlib
from pathlib import Path, PurePosixPath
from typing import IO, ClassVar, Literal

from pydantic import BaseModel, Field

from core.adapters import bsdtar, mupdf
from core.config import get_settings
from core.errors import OperationFailed, ValidationFailed
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation

PICTURES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".avif", ".jp2", ".tiff"}
MAX_PAGE_BYTES = 100_000_000


class ComicParams(BaseModel):
    page_size: Literal["fit", "a4", "letter"] = Field("fit", title="Page size")


def natural(name: str) -> list[tuple[int, int | str]]:
    """Order as people expect it: page 2 before page 10."""
    return [(0, int(p)) if p.isdigit() else (1, p.lower()) for p in re.split(r"(\d+)", name) if p]


def _is_page(name: str) -> bool:
    path = PurePosixPath(name)
    return path.suffix.lower() in PICTURES and not name.startswith(("__MACOSX/", ".", "._"))


def _unpack(src: Path, folder: Path, work: Path) -> list[Path]:
    """The pictures in reading order, saved under neutral names."""
    folder.mkdir(parents=True, exist_ok=True)
    found: list[tuple[str, Path]] = []
    total = 0

    def keep(name: str, stream: IO[bytes]) -> None:
        nonlocal total
        data = stream.read(MAX_PAGE_BYTES + 1)
        total += len(data)
        if len(data) > MAX_PAGE_BYTES or total > get_settings().max_unzipped_bytes:
            raise ValidationFailed("This comic would expand to too much data.")
        if len(found) >= get_settings().max_pages:
            raise ValidationFailed("This comic has too many pages.")
        path = folder / f"{len(found):05d}{PurePosixPath(name).suffix.lower()}"
        path.write_bytes(data)
        found.append((name, path))

    try:
        if zipfile.is_zipfile(src):
            with zipfile.ZipFile(src) as zf:
                for info in zf.infolist():
                    if _is_page(info.filename):
                        with zf.open(info) as stream:
                            keep(info.filename, stream)
        else:
            with bsdtar.as_tar(src, work) as tar:
                for member in tar:
                    file = tar.extractfile(member) if member.isreg() else None
                    if file is not None and _is_page(member.name):
                        keep(member.name, file)
    except RuntimeError as exc:
        raise OperationFailed("This comic is protected with a password.") from exc
    except (zipfile.BadZipFile, tarfile.TarError, zlib.error, EOFError, OSError) as exc:
        raise OperationFailed("This comic is damaged.") from exc
    if not found:
        raise ValidationFailed("There are no pictures in this file.")
    return [path for _, path in sorted(found, key=lambda f: natural(f[0]))]


@register_operation
class ComicToPdf(BaseOperation):
    id: ClassVar[str] = "ebook.comic_to_pdf"
    title: ClassVar[str] = "Comic book (CBZ, CBR) to PDF"
    title_vi: ClassVar[str] = "Truyện tranh (CBZ, CBR) sang PDF"
    group: ClassVar[str] = "ebook"
    input_types: ClassVar[list[str]] = [
        "application/vnd.comicbook+zip", "application/vnd.comicbook-rar",
    ]  # fmt: skip
    output_types: ClassVar[list[str]] = ["application/pdf"]
    params_schema: ClassVar[type[BaseModel]] = ComicParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = ComicParams.model_validate(params)
        pages = _unpack(inputs[0], ctx.work_dir / "pages", ctx.work_dir / "read")
        ctx.progress(0.4, "Building the PDF")
        out = ctx.output_dir / f"{inputs[0].stem or 'comic'}.pdf"
        mupdf.images_to_pdf(pages, out, p.page_size, 0, ctx.work_dir / "pdf")
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        work = outputs[0].parent.parent / "check"
        pages = _unpack(inputs[0], work / "pages", work / "read")
        with mupdf.open_doc(outputs[0]) as doc:
            count = doc.page_count
        ok = count >= len(pages)
        return FidelityReport(
            ok=ok,
            warnings=[] if ok else ["Some pages of the comic are missing."],
            details={"pages": count},
        )
