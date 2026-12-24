"""Pandoc through its command line. Replaceable behind this interface.

Always run with `--sandbox`: the document can then only be read from the file we name, never
other local files or URLs it mentions.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from core.adapters import proc
from core.config import get_settings
from core.errors import OperationFailed

_NO_PATH = re.compile(r"\S*[/\\]\S*")


def available() -> bool:
    return shutil.which(get_settings().pandoc_cmd) is not None


def _run(args: list[str], cwd: Path) -> str:
    exe = shutil.which(get_settings().pandoc_cmd)
    if exe is None:
        raise OperationFailed("Ebook creation is not available on this server.")
    code, stdout, stderr = proc.run_limited(
        [exe, "--sandbox", *args],
        timeout=get_settings().engine_timeout,
        env={**os.environ, "HOME": str(cwd)},
        cwd=cwd,
    )
    if code != 0:
        first = next(
            (ln for ln in stderr.splitlines() if ln.strip() and not ln.startswith("[WARNING]")), ""
        )
        raise OperationFailed(
            "This document could not be converted. It may be damaged or unsupported."
            + (f" ({_NO_PATH.sub('<path>', first)[:160]})" if first else "")
        )
    return stdout


_UNSAFE_SCHEMES = ("javascript:", "vbscript:", "data:", "file:")
# Pandoc AST nodes that carry attributes (id, classes, key-value pairs): position of the attribute.
_ATTR_AT = {"Div": 0, "Span": 0, "Header": 1, "Code": 0, "CodeBlock": 0, "Link": 0, "Image": 0}


def _clean(node: Any) -> Any:
    """Drop raw HTML, free-form attributes (onclick...) and script links from a Pandoc AST."""
    if isinstance(node, list):
        return [_clean(n) for n in node if not _is_raw(n)]
    if not isinstance(node, dict):
        return node
    out = {key: _clean(value) for key, value in node.items()}
    kind, content = out.get("t"), out.get("c")
    if kind in _ATTR_AT and isinstance(content, list):
        attr = content[_ATTR_AT[kind]]
        attr[2] = []  # keep the id and classes, lose key-value pairs
        if kind in ("Link", "Image"):
            target = content[2]
            if target[0].strip().lower().startswith(_UNSAFE_SCHEMES):
                target[0] = "#"
    return out


def _is_raw(node: Any) -> bool:
    return isinstance(node, dict) and node.get("t") in ("RawBlock", "RawInline")


def read_ast(src: Path, fmt: str, work_dir: Path) -> dict[str, Any]:
    work_dir.mkdir(parents=True, exist_ok=True)
    tree: dict[str, Any] = json.loads(_run(["-f", fmt, "-t", "json", str(src)], work_dir))
    return tree


def has_title(src: Path, fmt: str, work_dir: Path) -> bool:
    """True if the document itself carries a title (metadata or document properties)."""
    return bool(read_ast(src, fmt, work_dir).get("meta", {}).get("title"))


def to_epub(
    src: Path, fmt: str, out: Path, work_dir: Path, args: list[str], *, sanitize: bool = False
) -> None:
    """`sanitize` (Markdown, HTML): rebuild the document from a cleaned syntax tree."""
    work_dir.mkdir(parents=True, exist_ok=True)
    if sanitize:
        cleaned = work_dir / "clean.json"
        cleaned.write_text(json.dumps(_clean(read_ast(src, fmt, work_dir))), encoding="utf-8")
        src, fmt = cleaned, "json"
    _run(["-f", fmt, "-t", "epub3", "-o", str(out), *args, str(src)], work_dir)
    if not out.is_file() or out.stat().st_size == 0:
        raise OperationFailed("The book could not be created.")


def through_html(src: Path, fmt: str, work_dir: Path, *, embed: bool = False) -> dict[str, Any]:
    """Syntax tree of `src` read again from the HTML Pandoc makes of it.

    HTML inside Markdown is only passed along by the Markdown reader; this way it becomes real
    text, tables and so on. `embed` puts pictures stored in the file into the tree as data: links.
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    page = work_dir / "through.html"
    args = ["-f", fmt, "-t", "html5", "--math-method=mathml", "-o", str(page), str(src)]
    _run([*args, *(["-s", "--embed-resources"] if embed else [])], work_dir)
    if embed:  # keep only the body: the title would appear twice
        whole = page.read_text(encoding="utf-8")
        body = whole[whole.index(">", whole.index("<body")) + 1 : whole.rindex("</body>")]
        page.write_text(re.sub(r"(?s)<header\b.*?</header>", "", body, count=1), encoding="utf-8")
    return read_ast(page, "html", work_dir)


def write_ast(tree: dict[str, Any], fmt: str, out: Path, work_dir: Path, args: list[str]) -> None:
    work_dir.mkdir(parents=True, exist_ok=True)
    source = work_dir / "tree.json"
    source.write_text(json.dumps(tree), encoding="utf-8")
    _run(["-f", "json", "-t", fmt, "-o", str(out), *args, str(source)], work_dir)
    if not out.is_file():
        raise OperationFailed("The document could not be written.")


_A4 = (
    b'<w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" '
    b'w:left="1440" w:header="708" w:footer="708" w:gutter="0"/>'
)


def reference(kind: str, work_dir: Path, fonts: dict[str, str]) -> Path:
    """Pandoc's own template for `kind` (docx, pptx, odt) with other fonts.

    Its default is Aptos, which only new versions of Office have. Where it is missing, single
    Vietnamese letters can end up in a different font than the rest of the word.
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    original, changed = work_dir / f"default.{kind}", work_dir / f"reference.{kind}"
    _run(["-o", str(original), "--print-default-data-file", f"reference.{kind}"], work_dir)
    with zipfile.ZipFile(original) as src, zipfile.ZipFile(changed, "w") as out:
        for info in src.infolist():
            data = src.read(info)
            if info.filename.endswith(".xml"):
                if info.filename == "word/document.xml":  # A4 instead of US Letter
                    data = data.replace(b"</w:footnotePr>", b"</w:footnotePr>" + _A4, 1)
                for old, new in fonts.items():
                    data = data.replace(f'"{old}"'.encode(), f'"{new}"'.encode())
            out.writestr(info, data)
    return changed


def walk(node: Any) -> Iterator[dict[str, Any]]:
    """Every element of a syntax tree, in reading order."""
    if isinstance(node, list):
        for child in node:
            yield from walk(child)
    elif isinstance(node, dict):
        if "t" in node:
            yield node
        for child in node.values():
            if isinstance(child, list | dict):
                yield from walk(child)
