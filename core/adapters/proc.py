"""Run an external program with a time limit, killing it and its children when it overruns."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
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


def _limits(memory_mb: int | None, cpu_seconds: int) -> Callable[[], None] | None:
    if memory_mb is None:
        return None

    def apply() -> None:  # runs in the child, before the program starts
        if sys.platform != "win32":
            import resource

            limit = memory_mb * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
            resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))

    return apply


def run_limited(
    cmd: Sequence[str],
    *,
    timeout: float,
    env: Mapping[str, str] | None = None,
    cwd: Path | None = None,
    memory_mb: int | None = None,
    hide_window: bool = False,
) -> tuple[int, str, str]:
    """Return (exit code, stdout, stderr) as text. Raises OperationFailed on a timeout.

    `memory_mb` caps the child's address space (Linux/macOS only; ignored on Windows).
    `hide_window` keeps a program that insists on a window from showing it on Windows.
    """
    startup = None
    if sys.platform == "win32" and hide_window:
        startup = subprocess.STARTUPINFO()
        startup.dwFlags = subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = subprocess.SW_HIDE
    try:
        proc = subprocess.Popen(  # noqa: S603
            list(cmd),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=None if env is None else dict(env),
            cwd=cwd,
            startupinfo=startup,
            start_new_session=sys.platform != "win32",
            preexec_fn=_limits(memory_mb, int(timeout) + 5) if sys.platform != "win32" else None,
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
