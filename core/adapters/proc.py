"""Run an external program with a time limit, killing it and its children when it overruns."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from core.errors import OperationFailed


def _kill_tree(proc: subprocess.Popen[bytes]) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
        if sys.platform == "win32":  # kill() would leave Calibre's browser helper processes
            subprocess.run(  # noqa: S603
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],  # noqa: S607
                capture_output=True,
                check=False,
            )
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    proc.kill()
    proc.wait()


def run_limited(
    cmd: Sequence[str],
    *,
    timeout: float,
    env: Mapping[str, str] | None = None,
    cwd: Path | None = None,
) -> tuple[int, str, str]:
    """Return (exit code, stdout, stderr) as text. Raises OperationFailed on a timeout."""
    try:
        proc = subprocess.Popen(  # noqa: S603
            list(cmd),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=None if env is None else dict(env),
            cwd=cwd,
            start_new_session=sys.platform != "win32",
        )
    except FileNotFoundError as exc:
        raise OperationFailed("A required program is not installed on this server.") from exc
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        _kill_tree(proc)
        raise OperationFailed("The conversion took too long and was stopped.") from exc
    finally:
        _kill_tree(proc)
    return proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")
