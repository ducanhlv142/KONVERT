"""bsdtar (libarchive) through its command line: reads 7z, RAR, CAB, ISO and more.

It never unpacks anything to disk here. It rewrites the archive as a TAR stream on its output, which
Python reads entry by entry. Windows ships it as `tar.exe`.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import tarfile
import tempfile
import threading
from collections.abc import Iterator
from pathlib import Path

from core.config import get_settings
from core.errors import OperationFailed


def _exe() -> str | None:
    found = shutil.which(get_settings().bsdtar_cmd)
    if found is None and os.name == "nt":
        system = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "tar.exe"
        found = str(system) if system.exists() else None
    return found


def available() -> bool:
    return _exe() is not None


@contextlib.contextmanager
def as_tar(src: Path, work_dir: Path) -> Iterator[tarfile.TarFile]:
    """`src`, whatever archive it is, as an open TAR stream (entries come in order, once)."""
    exe = _exe()
    if exe is None:
        raise OperationFailed("This archive format is not available on this server.")
    work_dir.mkdir(parents=True, exist_ok=True)
    neutral = work_dir / f"input{src.suffix}"  # user file names can be awkward on a command line
    shutil.copyfile(src, neutral)
    with tempfile.TemporaryFile() as errors:
        proc = subprocess.Popen(  # noqa: S603
            [exe, "-cf", "-", "--format", "pax", f"@{neutral.name}"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors, cwd=work_dir,
            env={**os.environ, "LC_ALL": "C.UTF-8"},
        )  # fmt: skip
        timer = threading.Timer(get_settings().engine_timeout, proc.kill)
        timer.start()
        try:
            assert proc.stdout is not None
            try:
                with tarfile.open(fileobj=proc.stdout, mode="r|") as tar:
                    yield tar
            except (tarfile.TarError, EOFError) as exc:
                raise OperationFailed(_reason(errors)) from exc
            proc.stdout.read()  # let it finish, so its exit code tells whether all went well
            if proc.wait() != 0:
                raise OperationFailed(_reason(errors))
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            neutral.unlink(missing_ok=True)


def _reason(errors: object) -> str:
    errors.seek(0)  # type: ignore[attr-defined]
    said = errors.read(4000).decode("utf-8", "replace").lower()  # type: ignore[attr-defined]
    if "encrypt" in said or "passphrase" in said or "password" in said:
        return "This archive is protected with a password."
    return "This archive is damaged, or uses a method that is not supported."
