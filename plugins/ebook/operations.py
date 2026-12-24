"""Ebook operations: convert between ebook formats, and build an EPUB from a document."""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar, Literal

from pydantic import BaseModel, Field

from core.adapters import calibre, mupdf, pandoc
from core.detect import detect
from core.errors import ValidationFailed
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation
from plugins.ebook import common, palm

EBOOK_INPUTS = [common.EPUB, common.MOBI, common.AZW, common.FB2, common.DOCX, common.TXT,
                common.LIT, common.LRF, common.PDB]  # fmt: skip
EBOOK_OUTPUTS = [common.EPUB, common.MOBI, common.AZW, common.FB2, common.DOCX, common.TXT,
                 common.PDF, common.LIT, common.LRF, common.PDB, common.RTF,
                 common.HTMLZ]  # fmt: skip
EBOOK_KINDS = {"epub", "mobi", "azw3", "azw", "fb2", "docx", "txt", "lit", "lrf", "pdb"}


class ConvertParams(BaseModel):
    target: Literal[
        "epub", "mobi", "azw3", "fb2", "docx", "txt", "pdf", "rtf", "htmlz", "lit", "lrf", "pdb"
    ] = Field(
        "epub", title="Convert to",
        description="htmlz = web page with pictures in a ZIP; lit, lrf, pdb = old readers.",
    )  # fmt: skip
    paper: Literal["a4", "a5", "letter"] = Field(
        "a5", title="PDF page size", json_schema_extra={"show_if": {"target": ["pdf"]}}
    )


@register_operation
class EbookConvert(BaseOperation):
    id: ClassVar[str] = "ebook.convert"
    title: ClassVar[str] = "Convert ebook format"
    title_vi: ClassVar[str] = "Chuyển định dạng sách điện tử"
    group: ClassVar[str] = "ebook"
    input_types: ClassVar[list[str]] = EBOOK_INPUTS
    output_types: ClassVar[list[str]] = EBOOK_OUTPUTS
    params_schema: ClassVar[type[BaseModel]] = ConvertParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = ConvertParams.model_validate(params)
        src = inputs[0]
        ext = _extension(src)
        args = ["--output-profile", "default"]
        if ext == "txt":
            # Old Vietnamese files are often Windows-1258 with accents as separate characters:
            # hand Calibre clean precomposed UTF-8 instead.
            text, _encoding = common.decode_text(src)
            src = ctx.work_dir / "clean.txt"
            src.write_text(text, encoding="utf-8")
            args += ["--input-encoding", "utf-8"]
        if ext in ("txt", "pdb"):  # a Palm file keeps 31 plain ASCII characters of its title
            args += ["--title", common.stem(inputs[0])]  # the working copy is called "input"
        elif ext == "docx":
            args += ["--title", common.docx_title(src) or common.stem(inputs[0])]
        if p.target == "epub":
            args += ["--epub-version", "3"]
        elif p.target == "pdf":
            args += ["--paper-size", p.paper]
        elif p.target in ("txt", "pdb"):
            args += ["--txt-output-formatting", "plain"]
        args += common.reading_args(src, ext)
        ctx.progress(0.1, "Converting")
        out = ctx.output_dir / f"{common.stem(inputs[0])}.{p.target}"
        if p.target == "pdb":
            plain = calibre.convert(src, ext, "txt", ctx.work_dir / "calibre", args)
            title = calibre.metadata(src, ctx.work_dir / "meta").get("title", "")
            palm.write(common.decode_text(plain)[0], title or common.stem(inputs[0]), out)
        else:
            calibre.convert(src, ext, p.target, ctx.work_dir / "calibre", args).replace(out)
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        p = ConvertParams.model_validate(params)
        work = outputs[0].parent.parent / "check" / outputs[0].stem
        report = FidelityReport()
        src_ext = _extension(inputs[0])
        common.compare_words(
            common.plain_text(inputs[0], src_ext, work / "in"),
            common.plain_text(outputs[0], p.target, work / "out"),
            report,
        )
        # Older versions of Calibre put the title into LIT files, but cannot read it from there.
        if p.target in ("epub", "mobi", "azw3", "fb2", "lrf") and src_ext not in (
            "pdb",
            "lit",
            "txt",  # has no title: the book is called like the file
        ):
            _compare_titles(inputs[0], outputs[0], work, report)
        if p.target == "pdf":
            with mupdf.open_doc(outputs[0]) as doc:
                report.details["pages"] = doc.page_count
        report.details["target"] = p.target
        return report


def _extension(path: Path) -> str:
    return common.source_kind(path, EBOOK_KINDS)


def _compare_titles(src: Path, out: Path, work: Path, report: FidelityReport) -> None:
    before = calibre.metadata(src, work / "meta-in")
    after = calibre.metadata(out, work / "meta-out")
    report.details["title"] = after.get("title", "")
    report.details["author"] = after.get("author", "")
    if before.get("title") and not common.same_title(before["title"], after.get("title", "")):
        report.warnings.append(
            f"The title changed from '{before['title']}' to '{after.get('title', '')}'."
        )
        report.ok = False


DOCUMENT_INPUTS = [
    common.DOCX, "application/vnd.oasis.opendocument.text", "application/rtf",
    "text/markdown", "text/html",
]  # fmt: skip
COVERS = ["image/jpeg", "image/png"]
# Pandoc reader per real format. Raw HTML and attribute syntax (onclick, ids...) are switched off so
# a document cannot smuggle markup into the book; GitHub-style Markdown keeps tables.
_PANDOC_FORMAT = {
    "docx": "docx", "odt": "odt", "rtf": "rtf", "md": "gfm-raw_html+yaml_metadata_block",
    "markdown": "gfm-raw_html+yaml_metadata_block",
    "html": "html-raw_html-native_divs-native_spans",
    "htm": "html-raw_html-native_divs-native_spans",
}  # fmt: skip


class FromDocumentParams(BaseModel):
    title: str = Field("", title="Title", description="Empty = the document's own title.",
                       max_length=200)  # fmt: skip
    author: str = Field("", title="Author", max_length=200)
    language: str = Field(
        "vi", title="Language code", pattern=r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})?$",
        description="vi = Vietnamese, en = English...",
    )  # fmt: skip
    toc: bool = Field(True, title="Table of contents")
    toc_depth: Literal["1", "2", "3", "4"] = Field("3", title="Contents depth (heading levels)")
    split: Literal["1", "2"] = Field(
        "1", title="Start a new chapter file at heading level",
        description="1 = every top-level heading, 2 = every second-level heading too.",
    )  # fmt: skip


@register_operation
class FromDocument(BaseOperation):
    id: ClassVar[str] = "ebook.from_document"
    title: ClassVar[str] = "Make an EPUB from a Word, Markdown or HTML document"
    title_vi: ClassVar[str] = "Tạo EPUB từ tài liệu Word, Markdown hoặc HTML"
    group: ClassVar[str] = "ebook"
    input_types: ClassVar[list[str]] = [*DOCUMENT_INPUTS, *COVERS]
    output_types: ClassVar[list[str]] = [common.EPUB]
    params_schema: ClassVar[type[BaseModel]] = FromDocumentParams
    needs: ClassVar[list[list[str]]] = [DOCUMENT_INPUTS]
    max_inputs: ClassVar[int | None] = 2

    @staticmethod
    def _split(inputs: list[Path]) -> tuple[Path, Path | None]:
        covers = [p for p in inputs if detect(p, p.name).extension in ("jpg", "png")]
        documents = [p for p in inputs if p not in covers]
        if len(documents) != 1 or len(covers) > 1:
            raise ValidationFailed(
                "Choose one document, and optionally one JPEG or PNG picture as the cover."
            )
        return documents[0], covers[0] if covers else None

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = FromDocumentParams.model_validate(params)
        doc, cover = self._split(inputs)
        fmt = _PANDOC_FORMAT[common.source_kind(doc, set(_PANDOC_FORMAT))]
        work = ctx.work_dir / "pandoc"
        args = ["-M", f"lang={p.language}", f"--epub-chapter-level={p.split}"]
        if p.toc:
            args += ["--toc", "--toc-depth", p.toc_depth]
        if p.title:
            args += ["-M", f"title={p.title}"]
        elif not pandoc.has_title(doc, fmt, work):
            args += ["-M", f"title={common.docx_title(doc) or common.stem(doc)}"]
        if p.author:
            args += ["-M", f"author={p.author}"]
        if cover is not None:
            args += [f"--epub-cover-image={cover}"]
        out = ctx.output_dir / f"{common.stem(doc)}.epub"
        ctx.progress(0.2, "Building the book")
        kind = common.source_kind(doc, set(_PANDOC_FORMAT))
        pandoc.to_epub(
            doc, fmt, out, work, args, sanitize=kind in ("md", "markdown", "html", "htm")
        )
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        doc, cover = self._split(inputs)
        report = FidelityReport()
        work = outputs[0].parent.parent / "check" / outputs[0].stem
        ext = common.source_kind(doc, set(_PANDOC_FORMAT))
        source = common.plain_text(doc, ext, work) if ext == "docx" else _raw_text(doc, ext)
        common.compare_words(source, common.plain_text(outputs[0], "epub", work), report)
        if ext in ("html", "htm"):
            report.warnings.append("Pictures referenced by an HTML file are not included.")
        report.details["cover"] = cover is not None
        return report


def _raw_text(path: Path, ext: str) -> str | None:
    try:
        raw = common.decode_text(path)[0]
    except OSError:
        return None
    if ext in ("html", "htm"):
        return common.html_text(raw)
    return common.markdown_text(raw) if ext in ("md", "markdown") else raw
