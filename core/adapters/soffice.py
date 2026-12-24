"""Office conversions through headless LibreOffice. Replaceable behind this interface.

Safety:
* every call gets a throw-away user profile, so jobs cannot affect each other (and parallel
  conversions never fight over a profile lock);
* macros are disabled and external links are never updated (see `_PROFILE_XCU`);
* the process runs in its own session and the whole group is killed on timeout.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

from core import sandbox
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
    "rtf": "rtf",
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


def convert(src: Path, src_ext: str, target: str, out_dir: Path, work_dir: Path) -> Path:
    """Convert `src` to `target` (a key of FILTERS) and return the new file.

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
    if produced is None or produced.stat().st_size == 0:
        raise OperationFailed("This file could not be converted. It may be damaged or unsupported.")
    final = out_dir / f"{_safe_stem(src)}.{target}"
    shutil.move(produced, final)
    return final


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
    try:
        proc.communicate(timeout=get_settings().engine_timeout)
    except subprocess.TimeoutExpired as exc:
        _kill_group(proc)
        raise OperationFailed("The conversion took too long and was stopped.") from exc
    finally:
        _kill_group(proc)  # LibreOffice sometimes leaves its worker (oosplash/soffice.bin) behind


def _safe_stem(src: Path) -> str:
    return src.stem or "document"


def _kill_group(proc: subprocess.Popen[bytes]) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        if sys.platform == "win32":
            proc.kill()
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()
