"""Tesseract OCR through its command line. Replaceable behind this interface.

One call = one page image. Tesseract writes, in a single pass, a text-only PDF (invisible text in
its GlyphLessFont, to be laid over the original page), a TSV with per-word confidences and plain
text. Nothing here touches the original page image, so OCR never re-encodes a scan.

Safety: each call runs in its own process (own session on POSIX) with a timeout; on timeout the
process is killed. Tesseract reads only the image we give it and writes only into `work_dir`.
"""

from __future__ import annotations

import contextlib
import csv
import functools
import io
import os
import re
import shutil
import signal
import subprocess
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from core.config import get_settings
from core.errors import OperationFailed

_LANG_RE = re.compile(r"^[a-z_]{3,8}(\+[a-z_]{3,8})*$", re.IGNORECASE)


@dataclass
class OcrPage:
    """Result of one page: text layer PDF (one page), plain text and word confidences (0-100)."""

    layer_pdf: Path
    text: str
    confidences: list[float] = field(default_factory=list)

    @property
    def mean_confidence(self) -> float | None:
        if not self.confidences:
            return None
        return sum(self.confidences) / len(self.confidences)

    @property
    def word_count(self) -> int:
        return len(self.confidences)


def _exe() -> str | None:
    configured = get_settings().tesseract_cmd
    if os.path.sep in configured or "/" in configured:
        return configured if Path(configured).is_file() else None
    return shutil.which(configured)


def _env() -> dict[str, str]:
    env = {**os.environ, "OMP_THREAD_LIMIT": "1"}  # we parallelise pages ourselves
    tessdata = get_settings().tessdata_dir
    if tessdata:
        env["TESSDATA_PREFIX"] = tessdata
    return env


def available() -> bool:
    return _exe() is not None


@functools.lru_cache(maxsize=1)
def _languages_cached(exe: str, tessdata: str) -> frozenset[str]:
    out = _run([exe, "--list-langs"], timeout=30)
    langs = {line.strip() for line in out.splitlines()[1:] if line.strip()}
    return frozenset(langs)


def languages() -> frozenset[str]:
    """Installed language models, e.g. {"eng", "vie", "osd"}."""
    exe = _exe()
    if exe is None:
        return frozenset()
    return _languages_cached(exe, get_settings().tessdata_dir)


def require(langs: str) -> str:
    """Check Tesseract and the requested models ("vie+eng") are installed; returns the exe."""
    exe = _exe()
    if exe is None:
        raise OperationFailed("OCR is not available on this server (Tesseract is not installed).")
    if not _LANG_RE.match(langs):
        raise OperationFailed("Invalid OCR language.")
    missing = [lang for lang in langs.split("+") if lang not in languages()]
    if missing:
        raise OperationFailed(
            f"The OCR language model is not installed on this server: {', '.join(missing)}."
        )
    return exe


def detect_rotation(image: Path) -> int:
    """Clockwise rotation (0/90/180/270) that makes the text upright, from Tesseract's OSD.

    Returns 0 when the OSD model is missing, the page has too little text, or confidence is low.
    """
    exe = _exe()
    if exe is None or "osd" not in languages():
        return 0
    try:
        out = _run([exe, str(image), "stdout", "--psm", "0", "-l", "osd"], timeout=60)
    except OperationFailed:
        return 0  # OSD fails on pages with almost no text; that is not an error for the job
    rotate = re.search(r"Rotate:\s*(\d+)", out)
    conf = re.search(r"Orientation confidence:\s*([\d.]+)", out)
    if not rotate or not conf or float(conf.group(1)) < 2.0:
        return 0
    return int(rotate.group(1)) % 360


def ocr_page(image: Path, langs: str, dpi: int, work_dir: Path, name: str) -> OcrPage:
    """OCR one page image. `dpi` sets the size of the text-layer page (pixels / dpi * 72 pt)."""
    exe = require(langs)
    work_dir.mkdir(parents=True, exist_ok=True)
    base = work_dir / name
    _run(
        [
            exe, str(image), str(base), "-l", langs, "--dpi", str(dpi), "--psm", "3",
            "-c", "textonly_pdf=1", "-c", "tessedit_create_pdf=1",
            "-c", "tessedit_create_tsv=1", "-c", "tessedit_create_txt=1",
        ],
        timeout=get_settings().engine_timeout,
    )  # fmt: skip
    layer, tsv, txt = base.with_suffix(".pdf"), base.with_suffix(".tsv"), base.with_suffix(".txt")
    if not layer.is_file():
        raise OperationFailed("OCR did not produce a result for a page.")
    text = txt.read_text(encoding="utf-8", errors="replace") if txt.is_file() else ""
    confidences = (
        _parse_tsv(tsv.read_text(encoding="utf-8", errors="replace")) if tsv.is_file() else []
    )
    return OcrPage(layer_pdf=layer, text=normalize(text), confidences=confidences)


def normalize(text: str) -> str:
    """NFC (Vietnamese letters as single code points), trailing spaces and form feeds removed."""
    text = unicodedata.normalize("NFC", text).replace("\f", "")
    return "\n".join(line.rstrip() for line in text.splitlines()).strip("\n")


def _parse_tsv(tsv: str) -> list[float]:
    """Word-level confidences (TSV level 5, non-empty text, conf >= 0)."""
    confs: list[float] = []
    reader = csv.reader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE)
    header = next(reader, None)
    if not header or "conf" not in header:
        return confs
    i_level, i_conf, i_text = header.index("level"), header.index("conf"), header.index("text")
    for row in reader:
        if len(row) <= max(i_level, i_conf, i_text) or row[i_level] != "5":
            continue
        with contextlib.suppress(ValueError):
            conf = float(row[i_conf])
            if conf >= 0 and row[i_text].strip():
                confs.append(conf)
    return confs


def _run(cmd: list[str], timeout: int) -> str:
    proc = subprocess.Popen(  # noqa: S603
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=_env(),
        start_new_session=os.name == "posix",
    )
    try:
        out, _err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        _kill(proc)
        raise OperationFailed("OCR took too long and was stopped.") from exc
    if proc.returncode != 0:
        raise OperationFailed("OCR failed on a page. The image may be damaged or unsupported.")
    return out.decode("utf-8", errors="replace")


def _kill(proc: subprocess.Popen[bytes]) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
        if sys.platform == "win32":
            proc.kill()
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()
