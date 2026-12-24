"""Office conversions through headless LibreOffice. Replaceable behind this interface.

Safety:
* every call gets a throw-away user profile, so jobs cannot affect each other (and parallel
  conversions never fight over a profile lock);
* macros are disabled and external links are never updated (see `_PROFILE_XCU`);
* the process runs in its own session and the whole group is killed on timeout, or when the result
  grows out of all proportion (see `_run`).
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from core import sandbox
from core.adapters.proc import kill_tree
from core.config import get_settings
from core.errors import OperationFailed

# MacroSecurityLevel 3 = "very high" (only signed macros from trusted locations),
# DisableMacrosExecution = never run macros. Link updates: 0 = never (Writer), 1 = never (Calc/Impress).
_PROFILE_XCU = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="BlockUntrustedRefererLinks" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Writer/Content/Update"><prop oor:name="Link" oor:op="fuse"><value>0</value></prop></item>
<item oor:path="/org.openoffice.Office.Calc/Content/Update"><prop oor:name="Link" oor:op="fuse"><value>1</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Font/Substitution"><prop oor:name="Replacement" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Font/Substitution/FontPairs"><node oor:name="_0" oor:op="replace"><prop oor:name="Always" oor:op="fuse"><value>true</value></prop><prop oor:name="OnScreenOnly" oor:op="fuse"><value>false</value></prop><prop oor:name="ReplaceFont" oor:op="fuse"><value>Cambria</value></prop><prop oor:name="SubstituteFont" oor:op="fuse"><value>Liberation Serif</value></prop></node></item>
<item oor:path="/org.openoffice.Office.Common/Misc"><prop oor:name="FirstRun" oor:op="fuse"><value>false</value></prop></item>
</oor:items>
"""

# target extension -> LibreOffice export filter. Passed as ONE argv entry, so no shell quoting.
FILTERS: dict[str, str | None] = {
    "pdf": "pdf",
    "docx": "docx:MS Word 2007 XML",
    "doc": "doc:MS Word 97",
    "odt": "odt",
    "rtf": "rtf:Rich Text Format",  # by name: for a web page LibreOffice does not find it itself
    "txt": "txt:Text (encoded):UTF8",
    "html": "html",
    "xlsx": "xlsx:Calc MS Excel 2007 XML",
    "xls": "xls:MS Excel 97",
    "ods": "ods",
    # first sheet only; "," separator, '"' quote, UTF-8, quote text only when needed
    "csv": "csv:Text - txt - csv (StarCalc):44,34,76,1,,0,false",
    "pptx": "pptx:Impress MS PowerPoint 2007 XML",
    "ppt": "ppt:MS PowerPoint 97",
    "odp": "odp",
}


def available() -> bool:
    return shutil.which("soffice") is not None


def _write_profile(profile: Path) -> None:
    user = profile / "user"
    user.mkdir(parents=True, exist_ok=True)
    (user / "registrymodifications.xcu").write_text(_PROFILE_XCU, encoding="utf-8")


def convert(
    src: Path, src_ext: str, target: str, out_dir: Path, work_dir: Path, program: str = ""
) -> Path:
    """Convert `src` to `target` (a key of FILTERS) and return the new file.

    `program` (Writer, Calc, Impress or Draw): the one that has to open this kind of file. What
    LibreOffice does not understand it opens as plain text in Writer, and prints pages of rubbish.

    The input is copied to a neutral name first: LibreOffice decides the import filter from the
    extension, and user-supplied names can contain characters that are awkward for its CLI.
    """
    exe = shutil.which("soffice")
    if exe is None:
        raise OperationFailed("Office conversion is not available on this server.")
    if target not in FILTERS:
        raise OperationFailed(f"Unsupported target format: {target}.")

    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    staging = work_dir / "lo-out"
    staging.mkdir(exist_ok=True)
    neutral = work_dir / f"input.{src_ext}"
    if src_ext.startswith("fod") and not src.read_bytes()[:8].lstrip().startswith(b"<?xml"):
        # A flat file is only recognised by this first line.
        neutral.write_bytes(b'<?xml version="1.0" encoding="UTF-8"?>\n' + src.read_bytes())
    elif (src_ext, target) != ("docx", "txt") or not _end_with_paragraph(src, neutral):
        shutil.copyfile(src, neutral)

    # A new folder each time: LibreOffice names its control socket after it, and inside the sandbox
    # an old socket cannot be removed, so the same name would not work twice.
    profile = Path(tempfile.mkdtemp(prefix="lo-", dir=work_dir))
    _write_profile(profile)
    try:
        _run(exe, profile, target, staging, neutral, work_dir)
        if sandbox.active and not any(staging.iterdir()):
            # With a new profile LibreOffice restarts itself once, under the same name, which fails
            # for that reason. The profile is ready now, so it starts directly from a new place.
            profile = profile.rename(profile.with_name(profile.name + "-2"))
            _run(exe, profile, target, staging, neutral, work_dir)
    finally:
        shutil.rmtree(profile, ignore_errors=True)

    produced = next(iter(staging.glob(f"input.{target}")), None)
    if (
        produced is None
        or produced.stat().st_size == 0
        or (program and target == "pdf" and not _creator(produced).startswith(program))
    ):
        raise OperationFailed("This file could not be converted. It may be damaged or unsupported.")
    final = out_dir / f"{_safe_stem(src)}.{target}"
    shutil.move(produced, final)
    return final


def _creator(pdf: Path) -> str:
    from core.adapters import mupdf

    with mupdf.open_doc(pdf) as doc:
        return str(doc.metadata.get("creator") or "")


def _end_with_paragraph(src: Path, copy: Path) -> bool:
    """Write `copy` with an empty paragraph at the end if the document ends with a table.

    Word always puts one there, other programs may not. LibreOffice then writes the last cell of
    the table to a text file again and again, without end."""
    part = "word/document.xml"
    with contextlib.suppress(zipfile.BadZipFile, KeyError), zipfile.ZipFile(src) as old:
        xml = old.read(part)
        start = xml.rfind(b"</w:tbl>") + len(b"</w:tbl>")
        if start < len(b"</w:tbl>") or re.search(rb"<w:p[ />]", xml[start:]):
            return False
        with zipfile.ZipFile(copy, "w", zipfile.ZIP_DEFLATED) as new:
            for item in old.infolist():
                data = xml[:start] + b"<w:p/>" + xml[start:] if item.filename == part else None
                new.writestr(item, old.read(item) if data is None else data)
        return True
    return False


def _run(exe: str, profile: Path, target: str, staging: Path, src: Path, work_dir: Path) -> None:
    cmd = [
        exe, "--headless", "--norestore", "--nolockcheck", "--nodefault", "--nofirststartwizard",
        "--nologo", f"-env:UserInstallation={profile.as_uri()}",
        "--convert-to", FILTERS[target] or target, "--outdir", str(staging), str(src),
    ]  # fmt: skip
    env = {
        **os.environ, "HOME": str(work_dir), "SAL_USE_VCLPLUGIN": "svp",
        # Otherwise an unreachable network printer makes every conversion wait for minutes.
        "SAL_DISABLE_PRINTERLIST": "1", "SAL_DISABLE_DEFAULTPRINTER": "1",
    }  # fmt: skip
    proc = subprocess.Popen(  # noqa: S603
        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, start_new_session=True
    )
    end = time.monotonic() + get_settings().engine_timeout
    try:
        while True:
            try:
                proc.communicate(timeout=max(0.0, min(_LOOK_EVERY, end - time.monotonic())))
                break
            except subprocess.TimeoutExpired:
                if time.monotonic() >= end:
                    raise OperationFailed("The conversion took too long and was stopped.") from None
                if _size(staging) > _ENOUGH + 50 * src.stat().st_size:
                    raise OperationFailed(
                        "The result grew without end, so the conversion was stopped."
                    ) from None
    finally:  # LibreOffice sometimes leaves its worker (oosplash/soffice.bin) behind
        if sys.platform != "win32" or proc.poll() is None:
            kill_tree(proc)


_ENOUGH = 300 * 1024 * 1024
_LOOK_EVERY = 1.0  # seconds


def _size(folder: Path) -> int:
    total = 0
    for path in folder.iterdir():
        with contextlib.suppress(OSError):  # renamed or removed in this moment
            total += path.stat().st_size
    return total


def _safe_stem(src: Path) -> str:
    return src.stem or "document"
