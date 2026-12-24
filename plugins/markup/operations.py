"""Convert between Markdown, HTML, LaTeX, Typst, notebooks, wikis, Word and PDF."""

from __future__ import annotations

import re
import unicodedata
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any, ClassVar, Literal

from lxml import etree
from pydantic import BaseModel, Field

from core.adapters import mupdf, officetext, pandoc, soffice
from core.detect import detect
from core.errors import ValidationFailed
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation
from core.textfiles import read_text
from plugins.markup import pictures

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
ODT = "application/vnd.oasis.opendocument.text"
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
TEXT_TYPES = [
    "text/markdown", "text/html", "text/x-tex", "text/x-typst", "text/x-rst", "text/x-org",
    "text/x-asciidoc", "text/x-mediawiki", "text/x-textile", "text/x-opml",
    "application/x-ipynb+json",
]  # fmt: skip
LAYOUT_TYPES = [DOCX, ODT, "application/rtf", "application/epub+zip"]

READERS = {
    "md": "gfm+yaml_metadata_block", "markdown": "gfm+yaml_metadata_block", "html": "html",
    "htm": "html", "tex": "latex", "typ": "typst", "rst": "rst", "org": "org",
    "adoc": "asciidoc", "wiki": "mediawiki", "mediawiki": "mediawiki", "textile": "textile",
    "opml": "opml", "ipynb": "ipynb", "docx": "docx", "odt": "odt", "rtf": "rtf", "epub": "epub",
}  # fmt: skip
WRITERS = {
    "docx": "docx", "odt": "odt", "rtf": "rtf", "pptx": "pptx", "html": "html5", "md": "gfm",
    "txt": "plain", "tex": "latex", "typ": "typst", "rst": "rst", "org": "org",
    "adoc": "asciidoc", "wiki": "mediawiki", "ipynb": "ipynb",
}  # fmt: skip
# Files with a page layout. Pandoc keeps the words and the structure, not the look.
LAYOUT_SOURCES = {"docx", "odt", "rtf", "epub"}
LAYOUT_TARGETS = {"docx", "odt", "rtf", "pdf", "pptx"}
_VIETNAMESE = re.compile("[ăđơưĂĐƠƯ\u1ea0-\u1ef9]")
PICTURE_FILES = {"md", "tex", "typ", "rst", "org", "adoc", "wiki"}  # pictures come as own files


def _refused(kind: str) -> list[str]:
    """Results that make no sense for this source: the same format, or a layout we would lose."""
    same = {t for t in WRITERS if READERS.get(t) == READERS[kind]}
    return sorted(same | (LAYOUT_TARGETS if kind in LAYOUT_SOURCES else set()))


class ConvertParams(BaseModel):
    target: Literal[
        "docx", "pdf", "html", "md", "odt", "rtf", "txt", "tex", "typ", "rst", "org", "adoc",
        "wiki", "ipynb", "pptx",
    ] = Field("docx", title="Convert to",
              json_schema_extra={"not_from": {k: list(_refused(k)) for k in READERS}})  # fmt: skip
    toc: bool = Field(False, title="Table of contents")
    numbered: bool = Field(False, title="Number the headings")


def _kind(path: Path) -> str:
    found = detect(path, path.name)
    ext = found.extension
    if ext == "txt":  # e.g. a Markdown file called .txt is only plain text to us
        ext = path.suffix.lstrip(".").lower()
    if ext not in READERS:
        raise ValidationFailed(f"“{path.name}” is not a supported document.")
    return ext


# Marks a place or a style and shows nothing itself, like the anchors in MediaWiki headings or the
# place for its footnotes, which are read as footnotes anyway.
_EMPTY_TAG = re.compile(r"\s*(</?(span|div|references)\b[^>]*>|<!--.*?-->)\s*", re.S)


def _raw(tree: dict[str, Any], content: bool = False) -> list[str]:
    """Formats of the pieces that were only passed along, e.g. "html". `content`: not mere tags."""
    pieces = [n["c"] for n in pandoc.walk(tree) if n["t"] in ("RawBlock", "RawInline")]
    return [form for form, text in pieces if not (content and _EMPTY_TAG.fullmatch(text))]


# "show raw: set text(font: f) if f != none", also in Pandoc's own Typst files: Pandoc's reader then
# drops every piece of code, formula or link. Such a line only sets the look, which we do not keep.
_CONDITIONAL_STYLE = re.compile(r"^[ \t]*#?show\b.*\) if .*$", re.M)


def _unread(raw: str, tree: dict[str, Any]) -> list[str]:
    """What a Typst file contains more often than Pandoc's reader found it."""
    text = re.sub(r"(?<!:)//.*", "", re.sub(r"```.*?```", "", raw, flags=re.S))
    code = re.findall(r"`[^`\n]+`", text)
    text = re.sub(r"`[^`\n]+`", "", text)
    want = {
        "links": text.count("#link("),
        "formulas": len(re.findall(r"(?<!\\)\$", text)) // 2,
        "pieces of code": len(code),
    }
    found = Counter(n["t"] for n in pandoc.walk(tree["blocks"]))
    got = {"links": found["Link"], "formulas": found["Math"], "pieces of code": found["Code"]}
    return [f"Only {got[k]} of {n} {k} could be read." for k, n in want.items() if got[k] < n]


def load(path: Path, work: Path) -> tuple[dict[str, Any], str]:
    kind = _kind(path)
    src = path
    if kind not in LAYOUT_SOURCES:  # old encodings become clean UTF-8
        work.mkdir(parents=True, exist_ok=True)
        src = work / f"source.{kind}"
        text = read_text(path)[0]
        if kind == "typ":
            text = _CONDITIONAL_STYLE.sub("", text)
        src.write_text(text, encoding="utf-8")
    reader = READERS[kind]
    if kind in ("ipynb", "rtf"):  # their pictures have no file name of their own
        meta = pandoc.read_ast(src, reader, work)["meta"]
        return pandoc.through_html(src, reader, work, embed=True) | {"meta": meta}, kind
    tree = pandoc.read_ast(src, reader, work)
    if kind in ("md", "markdown") and any(f.startswith("html") for f in _raw(tree)):
        tree = pandoc.through_html(src, reader, work) | {"meta": tree["meta"]}
    return tree, kind


# Elements inside a line of text: no gap between them and their neighbours.
_INLINE = {"Emph", "Strong", "Strikeout", "Superscript", "Subscript", "SmallCaps", "Underline",
           "Quoted", "Cite", "Link", "Span"}  # fmt: skip


def text_of(node: Any) -> str:
    """Words of a syntax tree. Descriptions of pictures are left out: most formats hide them."""
    if isinstance(node, list):
        return "".join(text_of(child) for child in node)
    if not isinstance(node, dict):
        return ""
    if "t" not in node:
        return " ".join(text_of(child) for child in node.values())
    kind, content = node["t"], node.get("c", "")
    if kind in ("Str", "MetaString"):
        return str(content)
    if kind == "Code":
        return str(content[1])
    if kind in ("CodeBlock", "Math"):
        return f" {content[1]} "
    if kind == "Image":
        return " "
    if kind == "LineBlock":
        return " ".join(f" {text_of(line)}" for line in content)
    return text_of(content) if kind in _INLINE else f" {text_of(content)} "


def shape(tree: Any) -> Counter[str]:
    names = {"Header": "headings", "Table": "tables", "Image": "pictures", "Math": "formulas",
             "Note": "footnotes", "CodeBlock": "code blocks"}  # fmt: skip
    return Counter(names[n["t"]] for n in pandoc.walk(tree["blocks"]) if n["t"] in names)


@register_operation
class Convert(BaseOperation):
    id: ClassVar[str] = "markup.convert"
    title: ClassVar[str] = "Convert Markdown, HTML, LaTeX, notebooks…"
    title_vi: ClassVar[str] = "Chuyển Markdown, HTML, LaTeX, Notebook…"
    group: ClassVar[str] = "markup"
    input_types: ClassVar[list[str]] = [*TEXT_TYPES, *LAYOUT_TYPES]
    output_types: ClassVar[list[str]] = [
        *TEXT_TYPES[:8], TEXT_TYPES[10], *LAYOUT_TYPES[:3], PPTX, "application/pdf", "text/plain",
    ]  # fmt: skip
    params_schema: ClassVar[type[BaseModel]] = ConvertParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = ConvertParams.model_validate(params)
        src, work = inputs[0], ctx.work_dir / "pandoc"
        kind = _kind(src)
        if READERS[kind] == READERS.get(p.target):
            raise ValidationFailed(f"The file is already .{p.target}.")
        if kind in LAYOUT_SOURCES and p.target in LAYOUT_TARGETS:
            raise ValidationFailed(
                f"To keep the layout of a .{kind} file, use “Office to PDF”, "
                "“Convert Office format” or “Convert ebook format”."
            )
        ctx.progress(0.1, "Reading")
        tree, _ = load(src, work)
        stem = src.stem or "document"
        extra: list[Path] = []
        if p.target in PICTURE_FILES:
            extra = pictures.as_files(tree, src, ctx.output_dir, stem)
        elif p.target != "txt":
            pictures.embed(tree, src, web=p.target == "html")
        if p.target in ("ipynb", "wiki") and "title" in tree["meta"]:  # no place for a title there
            title = {"t": "Header", "c": [1, ["", [], []], tree["meta"]["title"]["c"]]}
            tree["blocks"].insert(0, title)
        args = ["--wrap=preserve"]
        if p.target != "wiki" and (p.target != "md" or tree["meta"]):
            args.append("-s")
        if _VIETNAMESE.search(text_of(tree["blocks"])) and "lang" not in tree["meta"]:
            args += ["-M", "lang=vi", "-M", "toc-title=Mục lục"]
        if p.target in ("docx", "pdf"):
            # LibreOffice has a look-alike with the same letter widths for both PDF fonts.
            code = "Courier New" if p.target == "pdf" else "Consolas"
            fonts = {"Aptos": "Calibri", "Aptos Display": "Calibri", "Consolas": code}
            args.append(f"--reference-doc={pandoc.reference('docx', work, fonts)}")
        if p.target == "pptx":
            fonts = {"Aptos": "Calibri", "Aptos Display": "Calibri"}
            args.append(f"--reference-doc={pandoc.reference('pptx', work, fonts)}")
        if p.target == "tex":
            args.append("--syntax-highlighting=none")  # plain verbatim blocks, no extra macros
        if p.target == "html":
            args.append("--math-method=mathml")
            if "title" not in tree["meta"]:
                args += ["-M", f"pagetitle={stem}"]
        if p.toc and p.target != "pdf":
            args.append("--toc")
        if p.numbered:
            args.append("--number-sections")
        ctx.progress(0.4, "Writing")
        out = ctx.output_dir / f"{stem}.{p.target}"
        if p.target == "pdf":
            out = _make_pdf(tree, work / f"{stem}.docx", ctx, args, p.toc)
        else:
            pandoc.write_ast(tree, WRITERS[p.target], out, work, args)
        return [out, *extra]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        """Read the result again: the same words, headings, tables, pictures and formulas."""
        p = ConvertParams.model_validate(params)
        work = outputs[0].parent.parent / "check"
        source, kind = load(inputs[0], work / "in")
        report = FidelityReport()
        if kind == "typ":
            report.warnings += _unread(read_text(inputs[0])[0], source)
        want = shape(source)
        if p.target == "txt":
            missing = 0
        elif p.target in PICTURE_FILES:
            missing = 0  # links to pictures elsewhere are kept as links
            report.details["pictures"] = len(outputs) - 1
        else:
            missing = pictures.embed(source, inputs[0], web=p.target == "html")
        if missing:
            report.warnings.append(
                f"{missing} pictures are not inside the file and could not be included."
            )
            want["pictures"] -= missing
        if lost := [f for f in _raw(source, content=True) if not f.startswith(p.target)]:
            report.warnings.append(f"{len(lost)} pieces of raw {lost[0]} code were left out.")
        text = _result_text(outputs[0], p.target, work / "out")
        words = text_of([source["meta"].get("title"), source["blocks"]])
        if want["footnotes"]:  # "word1" is the word and the number of its footnote
            text += " " + re.sub(r"(?<=[^\W\d_])\d+\b", " ", text)
        if p.target in {"txt", "pptx", "pdf", "rtf", "typ"}:  # formulas look different there
            formulas = [n for n in pandoc.walk(source["blocks"]) if n["t"] == "Math"]
            for formula in formulas:
                words = words.replace(f" {formula['c'][1]} ", " ", 1)
        ratio, examples = officetext.missing_ratio(words, text)
        report.details["words_missing"] = round(ratio, 4)
        if ratio > 0.02:
            report.warnings.append(
                f"{ratio:.0%} of the words are missing from the result ({', '.join(examples)})."
            )
        if p.target in ("docx", "odt", "html", "md", "rst", "org", "tex", "ipynb"):
            got = shape(load(outputs[0], work / "again")[0])
            for name, count in want.items():
                if got[name] < count:
                    report.warnings.append(f"Only {got[name]} of {count} {name} were kept.")
            report.details |= dict(want)
        report.ok = not report.warnings
        return report


Entry = tuple[int, str, int]  # level, title, page


def _make_pdf(
    tree: dict[str, Any], document: Path, ctx: JobContext, args: list[str], toc: bool
) -> Path:
    """LibreOffice leaves the table of contents of a Word file empty, so we write our own.

    The page numbers are known only after the first run; the numbers can move the text, so it is
    repeated until they are right.
    """
    headings = [n for n in pandoc.walk(tree["blocks"]) if n["t"] == "Header" and n["c"][0] <= 3]
    wanted: list[Entry] = [(h["c"][0], text_of(h["c"][2]).strip(), 0) for h in headings]
    for _ in range(4):
        blocks = [*_contents(headings, wanted, tree), *tree["blocks"]] if toc else tree["blocks"]
        pandoc.write_ast(tree | {"blocks": blocks}, "docx", document, document.parent, args)
        out = soffice.convert(document, "docx", "pdf", ctx.output_dir, ctx.work_dir / "lo")
        with mupdf.open_doc(out) as doc:
            found: list[Entry] = [(e[0], e[1].strip(), e[2]) for e in doc.get_toc()]
        found = [e for e in found if e[0] <= 3][-len(headings) :]  # our own title is the first one
        if not toc or found == wanted or len(found) != len(headings):
            break
        wanted = found
    return out


def _contents(headings: list[Any], entries: list[Entry], tree: dict[str, Any]) -> list[Any]:
    """A heading and a table: the titles as links, the pages on the right."""

    def cell(inlines: list[Any]) -> list[Any]:
        plain = {"t": "Plain", "c": inlines}
        return [["", [], []], {"t": "AlignDefault"}, 1, 1, [plain]]

    rows = []
    for heading, (level, title, page) in zip(headings, entries, strict=True):
        words = [{"t": "Str", "c": "\u2003" * (level - 1) + title}]
        link = {"t": "Link", "c": [["", [], []], words, [f"#{heading['c'][1][0]}", ""]]}
        number = [{"t": "Str", "c": str(page)}] if page else []
        rows.append([["", [], []], [cell([link]), cell(number)]])
    if not rows:
        return []
    vietnamese = _VIETNAMESE.search(text_of(tree["blocks"]))
    title_words = [{"t": "Str", "c": "Mục lục" if vietnamese else "Contents"}]
    widths = [
        [{"t": "AlignLeft"}, {"t": "ColWidth", "c": 0.9}],
        [{"t": "AlignRight"}, {"t": "ColWidth", "c": 0.1}],
    ]
    empty: list[Any] = [["", [], []], []]
    table = [["", [], []], [None, []], widths, empty, [[["", [], []], 0, [], rows]], empty]
    return [
        {"t": "Header", "c": [1, ["", ["unnumbered"], []], title_words]},
        {"t": "Table", "c": table},
    ]


def _result_text(out: Path, target: str, work: Path) -> str:
    """Words of the result. Where Pandoc's own reader skips parts, the file itself is looked at."""
    if target == "pdf":
        return mupdf.all_text(out)
    if target == "rtf":
        return _rtf_text(out.read_text(encoding="utf-8"))
    if target == "pptx":
        return _slide_text(out)
    if target == "txt":
        return unicodedata.normalize("NFKC", out.read_text(encoding="utf-8"))  # H₂O → H2O
    words = text_of(pandoc.read_ast(out, READERS[target], work))
    if target in PICTURE_FILES or target == "ipynb":
        words += "\n" + re.sub(r"</?\w+>", "", out.read_text(encoding="utf-8"))
    return words


def _rtf_text(raw: str) -> str:
    text = re.sub(r"\\u(-?\d+) ?\??", lambda m: chr(int(m[1]) % 65536), raw)
    text = re.sub(r"\\(par|line|cell)(?![a-z])", " ", text)
    return re.sub(r"\\[a-z]+-?\d* ?|[{}]", "", text)


def _slide_text(path: Path) -> str:
    """All paragraphs of all slides; python-pptx does not see those that contain a formula."""
    parts = []
    with zipfile.ZipFile(path) as zf:
        for name in zf.namelist():
            if re.fullmatch(r"ppt/(slides|notesSlides)/\w+\.xml", name):
                for par in etree.fromstring(zf.read(name)).iter("{*}p"):
                    parts.append("".join(t.text or " " for t in par.iter("{*}t", "{*}br")))
    return "\n".join(parts)
