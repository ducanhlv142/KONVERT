"""Calibre's command line tools (ebook-convert, ebook-meta). Replaceable behind this interface.

Calibre runs with its own throw-away configuration and cache folders, so nothing is read from or
written to the server user's profile. HTML input is not offered to it: Calibre would follow links
to other local files and copy them into the book.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path

from core.adapters import proc
from core.config import get_settings
from core.errors import OperationFailed


def _executable(name: str) -> str | None:
    """`ebook-convert` as configured, or the tool next to it (`ebook-meta`)."""
    configured = shutil.which(get_settings().calibre_cmd)
    if configured is None:
        return None
    if name == "ebook-convert":
        return configured
    sibling = Path(configured).with_name(name + Path(configured).suffix)
    return str(sibling) if sibling.exists() else shutil.which(name)


def available() -> bool:
    return _executable("ebook-convert") is not None


def _env(work_dir: Path) -> dict[str, str]:
    home = work_dir / "calibre-home"
    for sub in ("config", "cache", "tmp"):
        (home / sub).mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "HOME": str(home),
        "CALIBRE_CONFIG_DIRECTORY": str(home / "config"),
        "CALIBRE_CACHE_DIRECTORY": str(home / "cache"),
        "CALIBRE_TEMP_DIR": str(home / "tmp"),
        "QT_QPA_PLATFORM": "offscreen",
    }
    if sys.platform != "win32":
        env["QTWEBENGINE_CHROMIUM_FLAGS"] = "--no-sandbox"  # PDF output; the worker is isolated
    return env


def _failure(stderr: str) -> OperationFailed:
    low = stderr.lower()
    if "drm" in low:
        return OperationFailed("This book is protected by DRM and cannot be converted.")
    last = [line for line in stderr.strip().splitlines() if line.strip()][-1:]
    detail = re.sub(r"[A-Za-z]:\\\S+|/\S+", "", last[0]).strip() if last else ""
    return OperationFailed(
        "This book could not be converted. It may be damaged or unsupported."
        + (f" ({detail[:120]})" if detail else "")
    )


def convert(src: Path, src_ext: str, target: str, work_dir: Path, args: list[str]) -> Path:
    """Convert `src` (given as extension `src_ext`) to `target`; returns the file in `work_dir`."""
    exe = _executable("ebook-convert")
    if exe is None:
        raise OperationFailed("Ebook conversion is not available on this server.")
    work_dir.mkdir(parents=True, exist_ok=True)
    # Calibre picks its reader from the extension, and user file names can be awkward.
    neutral = work_dir / f"input.{src_ext}"
    shutil.copyfile(src, neutral)
    out = work_dir / f"output.{target}"
    code, _stdout, stderr = proc.run_limited(
        [exe, str(neutral), str(out), *args],
        timeout=get_settings().engine_timeout,
        env=_env(work_dir),
        cwd=work_dir,
    )
    if code != 0 or not out.is_file() or out.stat().st_size == 0:
        raise _failure(stderr)
    return out


def metadata(path: Path, work_dir: Path) -> dict[str, str]:
    """Title, author and language as `ebook-meta` reads them (empty dict if unreadable)."""
    exe = _executable("ebook-meta")
    if exe is None:
        return {}
    try:
        code, stdout, _ = proc.run_limited(
            [exe, str(path)], timeout=60, env=_env(work_dir), cwd=work_dir
        )
    except OperationFailed:
        return {}
    if code != 0:
        return {}
    found: dict[str, str] = {}
    for line in stdout.splitlines():
        key, sep, value = line.partition(":")
        key = key.strip().lower()
        if sep and key in ("title", "author(s)", "languages") and value.strip():
            found[{"author(s)": "author", "languages": "language"}.get(key, key)] = value.strip()
    return found
