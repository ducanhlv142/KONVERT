"""DWG to DXF through an external reader (separate process). Replaceable behind this interface.

Two readers are supported. The ODA File Converter reads DWG best, but its licence does not let us ship
it, so it is used only where the administrator installed it. GNU LibreDWG (`dwg2dxf`) is free
software, is built into the worker image and is used otherwise.
"""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from core.adapters import proc
from core.config import get_settings
from core.errors import OperationFailed

ODA = "ODA File Converter"
LIBREDWG = "LibreDWG"
_MEMORY_MB = 2048
_FAILED = "This DWG file could not be read. It may be damaged or from an unsupported version."


@dataclass(frozen=True)
class Converted:
    path: Path
    reader: str
    problems: int = 0  # errors the reader reported although it wrote a result


def is_dwg(path: Path) -> bool:
    with path.open("rb") as fh:
        return fh.read(4) == b"AC10"


def _oda() -> str | None:
    found = shutil.which(get_settings().oda_cmd)
    if found or sys.platform != "win32":
        return found
    # The Windows installer uses a folder with the version in its name and leaves PATH alone.
    base = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "ODA"
    installed = sorted(base.glob("ODAFileConverter*/ODAFileConverter.exe"))
    return str(installed[-1]) if installed else None


def reader() -> str | None:
    """Name of the reader that would be used, or None when there is none."""
    if _oda():
        return ODA
    return LIBREDWG if shutil.which(get_settings().dwg2dxf_cmd) else None


def to_dxf(src: Path, work_dir: Path) -> Converted:
    """Convert `src` to a DXF file in `work_dir`."""
    folder = work_dir / "dwg"
    (folder / "in").mkdir(parents=True, exist_ok=True)
    (folder / "out").mkdir(exist_ok=True)
    # A neutral name: the user's own could be read as an option or a file pattern.
    neutral = folder / "in" / "drawing.dwg"
    shutil.copyfile(src, neutral)
    target = folder / "out" / "drawing.dxf"
    oda = _oda()
    problems = _run_oda(oda, neutral, target) if oda else _run_libredwg(neutral, target)
    if not target.is_file() or target.stat().st_size == 0:
        raise OperationFailed(_FAILED)
    return Converted(target, ODA if oda else LIBREDWG, problems)


def _run_libredwg(src: Path, target: Path) -> int:
    exe = shutil.which(get_settings().dwg2dxf_cmd)
    if exe is None:
        raise OperationFailed("Reading DWG files is not available on this server.")
    code, _out, err = proc.run_limited(
        [exe, "-y", "-o", str(target), str(src)],
        timeout=get_settings().engine_timeout,
        memory_mb=_MEMORY_MB,
    )
    if code != 0:
        raise OperationFailed(_FAILED)
    return sum(line.startswith("ERROR") for line in err.splitlines())


def _run_oda(exe: str, src: Path, target: Path) -> int:
    # Arguments: input folder, output folder, version, type, recurse, audit, file filter.
    cmd = [exe, str(src.parent), str(target.parent), "ACAD2018", "DXF", "0", "1", src.name]
    if sys.platform == "linux" and "DISPLAY" not in os.environ:
        xvfb = shutil.which("xvfb-run")  # it is a desktop program and wants a screen
        if xvfb:
            cmd = [xvfb, "-a", *cmd]
    # The exit code is not reliable (it crashes on exit on Linux); the result file decides.
    proc.run_limited(cmd, timeout=get_settings().engine_timeout, hide_window=True)
    # Problems the audit found and repaired are written to a file next to the result.
    return int(target.with_name(target.name + ".err").is_file())
