"""Ghostscript (separate process) for PDF/A output. Replaceable behind this interface.

Always runs with `-dSAFER`. The sRGB profile is read from Ghostscript's own built-in copy
(`%rom%`), so no file outside the job folder is needed.
"""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

from core.adapters import proc
from core.config import get_settings
from core.errors import OperationFailed

# Found through Ghostscript's own library path: built in (`%rom%`) on some builds, a file under
# /usr/share/ghostscript/<version>/ on Debian and Ubuntu.
_ICC = "iccprofiles/default_rgb.icc"
_NO_PATH = re.compile(r"(?:[A-Za-z]:)?[\\/][^\s'\"()]+")
_LEVELS = {"1b": 1, "2b": 2, "3b": 3}


def _executable() -> str | None:
    names = [get_settings().gs_cmd]
    if sys.platform == "win32":
        names += ["gswin64c", "gswin32c"]
    return next((found for n in names if (found := shutil.which(n))), None)


def available() -> bool:
    return _executable() is not None


def _ps_string(text: str) -> str:
    return text.replace("\\", "/").replace("(", "\\(").replace(")", "\\)")


def _profile(exe: str) -> str:
    """Where this Ghostscript keeps its sRGB profile: a `%rom%` name or a file on disk."""
    rom = f"%rom%{_ICC}"
    code, _out, _err = proc.run_limited(
        [
            exe,
            "-q",
            "-dNODISPLAY",
            "-dNOPAUSE",
            "-dBATCH",
            "-c",
            f"({rom}) (r) file closefile quit",
        ],
        timeout=30,
    )
    if code == 0:
        return rom
    here = Path(exe).resolve().parent
    candidates = [
        *sorted(Path("/usr/share/ghostscript").glob(f"*/{_ICC}")),
        Path("/usr/share/color/icc/ghostscript/default_rgb.icc"),
        Path("/usr/share/color/icc/ghostscript/srgb.icc"),
        here.parent / "lib" / _ICC,
        here / _ICC,
    ]
    for path in candidates:
        if path.is_file():
            return str(path)
    raise OperationFailed("PDF/A conversion is not set up correctly on this server.")


def _hex_string(text: str) -> str:
    """A PostScript hex string holding `text` as UTF-16 (so Vietnamese titles survive)."""
    return "<FEFF" + text.encode("utf-16-be").hex().upper() + ">"


def _definition(title: str, level: str, profile: str) -> str:
    intent = "GTS_PDFA1"  # the output intent type is the same for every PDF/A part
    return f"""%!
[ /Title {_hex_string(title)} /DOCINFO pdfmark
/ICCProfile ({_ps_string(profile)}) def
[/_objdef {{icc_PDFA}} /type /stream /OBJ pdfmark
[{{icc_PDFA}} << /N 3 >> /PUT pdfmark
[{{icc_PDFA}} ICCProfile (r) file /PUT pdfmark
[/_objdef {{OutputIntent_PDFA}} /type /dict /OBJ pdfmark
[{{OutputIntent_PDFA}} <<
  /Type /OutputIntent /S /{intent} /DestOutputProfile {{icc_PDFA}}
  /OutputConditionIdentifier (sRGB) /Info (sRGB IEC61966-2.1) >> /PUT pdfmark
[{{Catalog}} << /OutputIntents [ {{OutputIntent_PDFA}} ] >> /PUT pdfmark
"""


def text(path: Path, work_dir: Path) -> str:
    """All text of a PDF as Ghostscript's own text extractor reads it (whitespace collapsed, NFC)."""
    import unicodedata

    exe = _executable()
    if exe is None:
        raise OperationFailed("PDF/A conversion is not available on this server.")
    work_dir.mkdir(parents=True, exist_ok=True)
    target = work_dir / f"{path.stem}.txt"
    code, _out, _err = proc.run_limited(
        [exe, "-dBATCH", "-dNOPAUSE", "-dQUIET", "-dSAFER", "-sDEVICE=txtwrite",
         "-sOutputFile=" + str(target), str(path)],
        timeout=get_settings().engine_timeout,
        cwd=work_dir,
    )  # fmt: skip
    if code != 0 or not target.is_file():
        raise OperationFailed("The text of the PDF could not be read for checking.")
    raw = target.read_bytes().decode("utf-8", "replace")
    return " ".join(unicodedata.normalize("NFC", raw).split())


def to_pdfa(src: Path, out: Path, level: str, title: str, work_dir: Path) -> str:
    """Convert `src` to PDF/A-`level`. Returns Ghostscript's messages (warnings about dropped features)."""
    exe = _executable()
    if exe is None:
        raise OperationFailed("PDF/A conversion is not available on this server.")
    work_dir.mkdir(parents=True, exist_ok=True)
    definition = work_dir / "pdfa_def.ps"
    profile = _profile(exe)
    definition.write_text(_definition(title, level, profile), encoding="ascii")
    code, stdout, stderr = proc.run_limited(
        [
            exe,
            "-dBATCH",
            "-dNOPAUSE",
            "-dQUIET",
            "-dSAFER",
            f"--permit-file-read={profile}",
            f"-dPDFA={_LEVELS[level]}",
            "-dPDFACompatibilityPolicy=1",
            "-sColorConversionStrategy=RGB",
            "-sDEVICE=pdfwrite",
            f"-sOutputFile={out}",
            str(definition),
            str(src),
        ],  # fmt: skip
        timeout=get_settings().engine_timeout,
        cwd=work_dir,
    )
    if code != 0 or not out.is_file() or out.stat().st_size == 0:
        lines = [ln.strip() for ln in (stderr + "\n" + stdout).splitlines() if ln.strip()]
        detail = _NO_PATH.sub("<path>", lines[-1])[:160] if lines else f"exit code {code}"
        raise OperationFailed(
            f"This PDF could not be converted to PDF/A. It may be damaged. ({detail})"
        )
    return (stdout + "\n" + stderr).strip()
