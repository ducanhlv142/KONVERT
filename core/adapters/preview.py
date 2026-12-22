"""Preview images (PDF page, picture, SVG) rendered in a separate, limited process.

A hostile file can hang or exhaust memory in a renderer. Doing it here keeps that out of the API
process: the child is killed on a timeout and, on Linux, runs under CPU and memory limits.
Run as a script by `render`; it is not meant to be imported by the API for rendering directly.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from core.adapters import proc
from core.config import get_settings
from core.errors import KonvertError, OperationFailed

_ROOT = Path(__file__).resolve().parents[2]


def render(kind: str, source: Path, width: int, page: int = 0) -> bytes:
    """PNG bytes. `kind` is "pdf" (page index `page`), "svg" or "image"."""
    s = get_settings()
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "out.png"
        env = {**os.environ, "PYTHONPATH": str(_ROOT), "PYTHONIOENCODING": "utf-8"}
        code, _out, err = proc.run_limited(
            [
                sys.executable,
                str(Path(__file__)),
                kind,
                str(source),
                str(width),
                str(page),
                str(target),
            ],
            timeout=s.preview_timeout,
            env=env,
            cwd=Path(tmp),
            memory_mb=s.preview_memory_mb,
        )
        if code != 0 or not target.is_file():
            message = next(
                (ln[6:].strip() for ln in err.splitlines() if ln.startswith("ERROR:")), ""
            )
            raise OperationFailed(message or "No preview could be made for this file.")
        return target.read_bytes()


def _main(argv: list[str]) -> int:
    kind, source, width, page, target = argv[1], Path(argv[2]), int(argv[3]), int(argv[4]), argv[5]
    from core.adapters import imaging, mupdf

    try:
        if kind == "pdf":
            png = mupdf.render_page_png(source, page, width)
        elif kind == "svg":
            png = imaging.thumbnail_png(mupdf.render_svg_png(source, 96), width)
        else:
            png = imaging.thumbnail_png(source, width)
    except KonvertError as exc:
        sys.stderr.write(f"ERROR: {exc.user_message}\n")
        return 2
    except MemoryError:
        sys.stderr.write("ERROR: This file is too large to preview.\n")
        return 3
    Path(target).write_bytes(png)
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv))
