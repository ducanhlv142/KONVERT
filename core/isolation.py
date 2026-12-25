"""Run one job in its own process, which can only see that job's files.

Parsers for PDF, Office, CAD and media are large C libraries reading files from strangers. The worker
therefore never opens a user's file itself: `run` starts `python -m core.isolation`, which locks
itself in with Landlock (see core/sandbox.py) and then runs the operation. The job's settings go in
through stdin (never the command line, they may hold a password) and progress and the result come
back as one JSON object per line. The parent treats those lines as untrusted, too.

KONVERT_JOB_ISOLATION: "auto" locks in when the kernel can, "required" refuses to run jobs when it
cannot, "off" runs operations inside the worker.
"""

from __future__ import annotations

import contextlib
import ctypes
import importlib
import json
import logging
import os
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from core import sandbox
from core.adapters import proc
from core.config import get_settings
from core.errors import KonvertError, NotFoundError, OperationFailed
from core.pipeline import run_operation
from core.registry import FidelityReport, JobContext, Registry, get_registry

log = logging.getLogger("konvert.isolation")

_ROOT = Path(__file__).resolve().parents[1]
_MAX_LINE = 4 * 1024 * 1024
_HIDDEN = (
    "KONVERT_REDIS_URL",
    "KONVERT_DATABASE_URL",
    "KONVERT_DATA_DIR",
    "KONVERT_GOOGLE_CLIENT_SECRET",
)
_GRACE_SECONDS = 10


# Jobs of this process, for `stop`: the child of each one, and why it was stopped.
_running: dict[str, subprocess.Popen[bytes]] = {}
_reasons: dict[str, Exception] = {}


class JobCrashed(Exception):
    """The job process ended without a usable answer. The text is for the log, not for users."""


def run(
    registry: Registry, op_id: str, inputs: list[Path], raw_params: dict[str, Any], ctx: JobContext
) -> tuple[list[Path], FidelityReport]:
    """Like `run_operation`, but in a separate process unless isolation is switched off."""
    mode = get_settings().job_isolation
    if mode == "off":
        return run_operation(registry, op_id, inputs, raw_params, ctx)
    if mode == "required" and sandbox.abi() == 0:
        log.error("KONVERT_JOB_ISOLATION=required, but this kernel has no Landlock")
        raise OperationFailed("This server is not set up to process files safely.")
    op = registry.get(op_id)
    if op is None:
        raise NotFoundError(f"Unknown operation: {op_id}")
    scratch = ctx.work_dir / "tmp"
    scratch.mkdir(parents=True, exist_ok=True)
    ctx.output_dir.mkdir(parents=True, exist_ok=True)  # the job may only write to existing folders
    request = {
        "op": op_id,
        "module": type(op).__module__,  # loading only this plugin keeps the start short
        "inputs": [str(p) for p in inputs],
        "params": raw_params,
        "job_id": ctx.job_id,
        "parent": os.getpid(),
        "work_dir": str(ctx.work_dir),
        "output_dir": str(ctx.output_dir),
    }
    child = subprocess.Popen(  # noqa: S603
        [sys.executable, "-m", "core.isolation"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,  # library chatter can quote the document
        env=_environment(scratch),
        cwd=_ROOT,
    )
    _running[ctx.job_id] = child
    try:
        assert child.stdin is not None and child.stdout is not None
        with contextlib.suppress(BrokenPipeError, OSError):
            child.stdin.write(json.dumps(request).encode())
            child.stdin.close()
        answer: dict[str, Any] | None = None
        while line := child.stdout.readline(_MAX_LINE):
            message = _parse(line)
            if "progress" in message:
                ctx.progress(float(message["progress"]), str(message.get("message", "")))
            else:
                answer = message
        child.wait(timeout=_GRACE_SECONDS)
    finally:  # also on a time limit, which arrives here as an exception
        del _running[ctx.job_id]
        _stop(child)
        _remove_old_sockets()
    if reason := _reasons.pop(ctx.job_id, None):
        raise reason
    if answer is None:
        raise JobCrashed(f"exit code {child.returncode}")
    if "error" in answer:
        raise OperationFailed(str(answer["error"])[:500])
    if "outputs" not in answer:
        raise JobCrashed(str(answer.get("crash", "no result"))[:80])
    return _outputs(answer["outputs"], ctx.output_dir), FidelityReport.model_validate(
        answer.get("fidelity") or {}
    )


def _environment(scratch: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k.upper() not in _HIDDEN}
    env |= {"PYTHONPATH": str(_ROOT), "PYTHONIOENCODING": "utf-8"}
    env |= dict.fromkeys(("TMPDIR", "TMP", "TEMP"), str(scratch))
    if sys.platform != "win32":
        env["HOME"] = str(scratch)
    return env


def _parse(line: bytes) -> dict[str, Any]:
    try:
        message = json.loads(line)
    except ValueError as exc:
        raise JobCrashed("unreadable answer") from exc
    if not isinstance(message, dict):
        raise JobCrashed("unreadable answer")
    return message


def _outputs(names: object, folder: Path) -> list[Path]:
    """Only plain files directly in the job's folder: no paths, no links."""
    if not isinstance(names, list) or not names:
        raise JobCrashed("no outputs")
    found = []
    for name in names:
        path = folder / str(name)
        if path.parent != folder or path.name != name or path.is_symlink() or not path.is_file():
            raise JobCrashed("unexpected output")
        found.append(path)
    return found


def _remove_old_sockets(folder: Path = Path("/tmp")) -> None:  # noqa: S108
    """LibreOffice cannot remove its control socket from inside the sandbox. Do it for jobs that
    must be over by now; a younger socket may belong to a job that is still running."""
    if sys.platform == "win32":
        return
    oldest = time.time() - get_settings().job_time_limit - 60
    for path in folder.glob(f"OSL_PIPE_{os.getuid()}_*"):
        with contextlib.suppress(OSError):
            info = path.lstat()
            if stat.S_ISSOCK(info.st_mode) and info.st_mtime < oldest:
                path.unlink()


def stop(job_id: str, reason: Exception) -> None:
    """End a job that another thread of this process is running; `run` raises `reason` there."""
    if (child := _running.get(job_id)) is not None:
        _reasons[job_id] = reason
        _end(child)


def _end(child: subprocess.Popen[bytes]) -> None:
    """Ask first, so the job can stop the engine it started; then kill. Windows cannot ask."""
    if child.poll() is not None:
        return
    if sys.platform == "win32":
        proc.kill_tree(child)
    else:
        child.terminate()
    try:
        child.wait(timeout=_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()


def _stop(child: subprocess.Popen[bytes]) -> None:
    _end(child)
    for pipe in (child.stdin, child.stdout):
        if pipe is not None:
            with contextlib.suppress(OSError):
                pipe.close()


# --- in the job process ------------------------------------------------------------------------
def _leave(_signum: int, _frame: object) -> None:
    raise SystemExit(143)  # unwinds through the adapters, which then stop their engines


def _follow_parent(parent: int) -> None:
    """Stop when the worker is killed (this is how a cancelled job ends)."""
    signal.signal(signal.SIGTERM, _leave)
    if sys.platform == "linux":
        ctypes.CDLL(None).prctl(1, signal.SIGTERM, 0, 0, 0)  # PR_SET_PDEATHSIG
        if os.getppid() != parent:  # it was gone before the line above
            raise SystemExit(143)


def _readable(inputs: list[Path]) -> list[Path]:
    s = get_settings()
    extra = [Path(p) for p in (s.models_dir, s.tessdata_dir, s.font_path) if p]
    # Our code, but not the whole project folder: during development the data folder is inside it.
    return [_ROOT / "core", _ROOT / "plugins", *inputs, *extra]


def _main() -> int:
    # The answers get a private copy of stdout: a library printing something cannot disturb them.
    channel = os.fdopen(os.dup(1), "w", encoding="utf-8")
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, 1)

    def send(**message: Any) -> None:
        channel.write(json.dumps(message) + "\n")
        channel.flush()

    request = json.loads(sys.stdin.buffer.read())
    _follow_parent(request["parent"])
    inputs = [Path(p) for p in request["inputs"]]
    out_dir, work_dir = Path(request["output_dir"]), Path(request["work_dir"])
    importlib.import_module("plugins")  # found through the project folder, which closes now
    try:
        sandbox.restrict(read=_readable(inputs), write=[out_dir], links=[work_dir])
        ctx = JobContext(
            request["job_id"],
            work_dir,
            out_dir,
            report=lambda f, m: send(progress=f, message=m[:200]),
        )
        importlib.import_module(request["module"])
        outputs, report = run_operation(
            get_registry(), request["op"], inputs, request["params"], ctx
        )
        send(outputs=[p.name for p in outputs], fidelity=report.model_dump(mode="json"))
    except KonvertError as exc:
        send(error=exc.user_message)
    except Exception as exc:
        send(crash=type(exc).__name__)
    return 0


if __name__ == "__main__":
    sys.exit(_main())
