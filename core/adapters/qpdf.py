"""Structural PDF work through pikepdf (qpdf). Swap this module to change engines."""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import pikepdf

from core.config import get_settings
from core.errors import OperationFailed


@dataclass(frozen=True)
class PdfInfo:
    pages: int | None
    encrypted: bool


def open_pdf(path: Path, password: str = "") -> pikepdf.Pdf:
    """Open a PDF, turning engine errors into messages that are safe to show."""
    try:
        pdf = pikepdf.open(path, password=password)
    except pikepdf.PasswordError as exc:
        msg = "Wrong password." if password else "This PDF is password-protected. Unlock it first."
        raise OperationFailed(msg) from exc
    except (pikepdf.PdfError, OSError) as exc:
        raise OperationFailed("This file is not a valid PDF or is damaged.") from exc
    if len(pdf.pages) > get_settings().max_pages:
        pdf.close()
        raise OperationFailed(f"Too many pages (limit {get_settings().max_pages}).")
    return pdf


@dataclass(frozen=True)
class ArchiveRisks:
    """Things in a PDF that PDF/A forbids; `strip_for_archive` removes them."""

    attachments: int
    javascript: bool
    title: str


def _is_js_action(obj: object) -> bool:
    try:
        return bool(obj.get("/S") == "/JavaScript")  # type: ignore[attr-defined]
    except (AttributeError, TypeError, ValueError):
        return False


def strip_for_archive(src: Path, out: Path, keep_attachments: bool) -> ArchiveRisks:
    """Write a copy of `src` without JavaScript and (unless kept) attached files; report what was removed."""
    removed_files = 0
    javascript = False
    with open_pdf(src) as pdf:
        title = str(pdf.docinfo.get("/Title", "")).strip() if pdf.docinfo is not None else ""
        root = pdf.Root
        if "/OpenAction" in root and _is_js_action(root.OpenAction):
            del root["/OpenAction"]
            javascript = True
        for holder in [root, *pdf.pages]:
            if "/AA" in holder:
                del holder["/AA"]
                javascript = True
        names = root.get("/Names")
        if names is not None and "/JavaScript" in names:
            del names["/JavaScript"]
            javascript = True
        for page in pdf.pages:
            kept = []
            for annot in page.get("/Annots", []):
                if annot.get("/Subtype") == "/FileAttachment" and not keep_attachments:
                    removed_files += 1
                    continue
                if "/AA" in annot:
                    del annot["/AA"]
                    javascript = True
                if "/A" in annot and _is_js_action(annot.A):
                    del annot["/A"]
                    javascript = True
                kept.append(annot)
            if "/Annots" in page:
                page["/Annots"] = pikepdf.Array(kept)
        if not keep_attachments:
            removed_files += len(pdf.attachments)
            for name in list(pdf.attachments.keys()):
                del pdf.attachments[name]
        pdf.save(out)
    return ArchiveRisks(removed_files, javascript, title)


def pdf_info(path: Path) -> PdfInfo:
    """Page count and encryption flag; never raises (used right after upload)."""
    try:
        with pikepdf.open(path) as pdf:
            return PdfInfo(len(pdf.pages), pdf.is_encrypted)
    except pikepdf.PasswordError:
        return PdfInfo(None, True)
    except (pikepdf.PdfError, OSError):
        return PdfInfo(None, False)


def merge(paths: list[Path], out: Path) -> None:
    sources = [open_pdf(p) for p in paths]
    try:
        with pikepdf.new() as dst:
            for src in sources:
                dst.pages.extend(src.pages)
            dst.save(out)
    finally:
        for src in sources:
            src.close()


def build(src: Path, pages: list[tuple[int, int]], out: Path) -> None:
    """Write a new PDF made of (zero-based page, extra clockwise rotation) in the given order."""
    with open_pdf(src) as pdf, pikepdf.new() as dst:
        base: dict[int, int] = {}  # source page -> its own /Rotate, before any change
        for index, rotation in pages:
            page = pdf.pages[index]
            if index in base:
                # A repeated page needs its own page object, or rotating one copy rotates both.
                clone = dst.make_indirect(
                    pikepdf.Dictionary(dict(dst.copy_foreign(page.obj).items()))
                )
                dst.pages.append(pikepdf.Page(clone))
            else:
                dst.pages.append(page)
                base[index] = int(dst.pages[-1].obj.get("/Rotate", 0))
            dst.pages[-1].obj["/Rotate"] = (base[index] + rotation) % 360
        dst.save(out)


def split_groups(src: Path, groups: list[list[int]], outs: list[Path]) -> None:
    with open_pdf(src) as pdf:
        for group, out in zip(groups, outs, strict=True):
            with pikepdf.new() as dst:
                for index in group:
                    dst.pages.append(pdf.pages[index])
                dst.save(out)


def group_by_size(src: Path, max_bytes: int) -> list[list[int]]:
    """Greedy page groups whose saved size stays under `max_bytes` (a single page may exceed it)."""
    groups: list[list[int]] = []
    with open_pdf(src) as pdf:
        current: list[int] = []
        for index in range(len(pdf.pages)):
            candidate = [*current, index]
            if current and _saved_size(pdf, candidate) > max_bytes:
                groups.append(current)
                current = [index]
            else:
                current = candidate
        if current:
            groups.append(current)
    return groups


def _saved_size(pdf: pikepdf.Pdf, indexes: list[int]) -> int:
    buf = BytesIO()
    with pikepdf.new() as dst:
        for i in indexes:
            dst.pages.append(pdf.pages[i])
        dst.save(buf)
    return buf.tell()


def compress_lossless(src: Path, out: Path) -> None:
    """Re-pack streams and objects without touching page content or images."""
    with open_pdf(src) as pdf:
        pdf.remove_unreferenced_resources()
        pdf.save(
            out,
            compress_streams=True,
            recompress_flate=True,
            object_stream_mode=pikepdf.ObjectStreamMode.generate,
        )


def encrypt(
    src: Path,
    out: Path,
    user_password: str,
    owner_password: str = "",
    *,
    allow_print: bool = True,
    allow_copy: bool = True,
    allow_edit: bool = True,
) -> None:
    restricted = not (allow_print and allow_copy and allow_edit)
    owner = owner_password or (secrets.token_urlsafe(18) if restricted else user_password)
    perms = pikepdf.Permissions(
        print_lowres=allow_print,
        print_highres=allow_print,
        extract=allow_copy,
        accessibility=True,
        modify_other=allow_edit,
        modify_annotation=allow_edit,
        modify_form=allow_edit,
        modify_assembly=allow_edit,
    )
    with open_pdf(src) as pdf:
        pdf.save(
            out, encryption=pikepdf.Encryption(user=user_password, owner=owner, R=6, allow=perms)
        )


def decrypt(src: Path, out: Path, password: str) -> None:
    with open_pdf(src, password) as pdf:
        pdf.save(out, encryption=False)
