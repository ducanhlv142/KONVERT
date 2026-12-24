"""Files of programs that the tests cannot write themselves; see tests/samples/README.md."""

from __future__ import annotations

import zipfile
from pathlib import Path

_ALL = Path(__file__).parent / "samples" / "drawings-and-office.zip"


def sample(name: str, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / name
    with zipfile.ZipFile(_ALL) as samples:
        out.write_bytes(samples.read(name))
    return out
