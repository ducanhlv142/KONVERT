"""Jobs run in their own process, and on Linux that process is locked in with Landlock."""

from __future__ import annotations

import contextlib
import os
import shutil
import socket
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pymupdf
import pytest

from core import isolation, sandbox
from core.adapters import calibre, ffmpeg, ghostscript, preview, verapdf
from core.config import get_settings
from core.errors import KonvertError, OperationFailed
from core.registry import JobContext, load_plugins
from tests import imgkit
from tests.officekit import make_docx
from tests.pdfkit import make_pdf, nfc, page_texts
from tests.test_ai import make_photo
from tests.test_ai import needs_fast as needs_model
from tests.test_cad import make_dxf
from tests.test_dwg import SAMPLES, needs_reader
from tests.test_ebook import make_epub, needs_pandoc
from tests.test_media import clip
from tests.test_ocr import needs_tesseract, scan_pdf, text_image

LOCKED = sandbox.abi() > 0
needs_landlock = pytest.mark.skipif(not LOCKED, reason="this kernel has no Landlock")


def job(op: str, src: Path, params: dict, tmp: Path):  # type: ignore[no-untyped-def]
    ctx = JobContext("j" * 22, tmp / "job" / ".work", tmp / "job")
    return isolation.run(load_plugins(), op, [src], params, ctx)


@pytest.mark.skipif(not os.environ.get("KONVERT_TEST_REQUIRE_ALL"), reason="only in CI")
def test_ci_really_tests_the_sandbox() -> None:
    assert sandbox.abi() >= 4, "the tests below would be skipped"


# --- what a hijacked job could try --------------------------------------------------------------
def attempt(tmp: Path, code: str) -> str:
    """Run `code` in a locked process that may read allowed/ and write job/; returns what it printed."""
    for name in ("allowed", "job", "other"):
        (tmp / name).mkdir(exist_ok=True)
    (tmp / "allowed" / "input.txt").write_text("my own file")
    (tmp / "other" / "secret.txt").write_text("someone else's file")
    script = f"""
        import os, socket, subprocess, sys
        from pathlib import Path
        from core import sandbox
        tmp = Path({str(tmp)!r})
        sandbox.restrict(read=[tmp / "allowed"], write=[tmp / "job"])
        try:
            {code}
        except OSError as exc:
            print("refused", type(exc).__name__)
    """
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", textwrap.dedent(script)],
        capture_output=True, text=True, timeout=60, check=False,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).parents[1])},
    )  # fmt: skip
    return done.stdout.strip() or done.stderr[-300:]


@needs_landlock
@pytest.mark.parametrize(
    "code",
    [
        'print((tmp / "other" / "secret.txt").read_text())',
        'print(os.listdir(tmp / "other"))',
        '(tmp / "other" / "new.txt").write_text("x"); print("written")',
        '(tmp / "allowed" / "input.txt").write_text("x"); print("changed")',
        '(tmp / "allowed" / "input.txt").unlink(); print("deleted")',
        '(tmp / "job" / "link").symlink_to(tmp / "other" / "secret.txt"); print("linked")',
        'os.link(tmp / "other" / "secret.txt", tmp / "job" / "hard"); print("linked")',
        'print(Path(f"/proc/{os.getppid()}/environ").read_bytes())',
        "print(os.listdir(Path.home()))",
    ],
)
def test_reaching_outside_is_refused(tmp_path: Path, code: str) -> None:
    assert attempt(tmp_path, code).startswith("refused")
    assert (tmp_path / "other" / "secret.txt").read_text() == "someone else's file"


@needs_landlock
def test_own_files_still_work(tmp_path: Path) -> None:
    code = (
        '(tmp / "job" / "out.txt").write_text((tmp / "allowed" / "input.txt").read_text()); '
        '(tmp / "job" / "out.txt").rename(tmp / "job" / "final.txt"); print("done")'
    )
    assert attempt(tmp_path, code) == "done"
    assert (tmp_path / "job" / "final.txt").read_text() == "my own file"


@needs_landlock
def test_programs_started_by_the_job_are_locked_in_too(tmp_path: Path) -> None:
    code = (
        'r = subprocess.run(["cat", tmp / "other" / "secret.txt"], capture_output=True, text=True); '
        'print("engine:", r.returncode, r.stdout)'
    )
    assert attempt(tmp_path, code) == "engine: 1"


@pytest.mark.skipif(sandbox.abi() < 4, reason="needs Landlock 4 (Linux 6.7)")
def test_no_tcp_connection_even_to_this_machine(tmp_path: Path) -> None:
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        code = f'socket.create_connection(("127.0.0.1", {port}), 5); print("connected")'
        assert attempt(tmp_path, code) == "refused PermissionError"


# --- every engine works from inside ---------------------------------------------------------------
def test_pdf(tmp_path: Path) -> None:
    src = make_pdf(tmp_path / "a.pdf", 2, fonts=True)
    (out,), report = job("pdf.watermark", src, {"text": "Bản nháp"}, tmp_path)
    assert report.ok and nfc("Bản nháp") in page_texts(out)[0]


def test_image(tmp_path: Path) -> None:
    (out,), report = job(
        "image.convert", imgkit.make(tmp_path / "a.png", "PNG"), {"target": "webp"}, tmp_path
    )
    assert report.ok and out.suffix == ".webp"


def test_cad(tmp_path: Path) -> None:
    (out,), report = job("cad.dxf_convert", make_dxf(tmp_path / "a.dxf"), {}, tmp_path)
    assert report.ok and pymupdf.open(out).page_count == 1


@needs_reader
def test_dwg(tmp_path: Path) -> None:
    (out,), report = job("cad.dwg_to_dxf", SAMPLES / "example_2018.dwg", {}, tmp_path)
    assert report.ok, report.warnings
    assert out.name == "example_2018.dxf" and report.details["objects_in_model_space"] == 68


@pytest.mark.skipif(not shutil.which("soffice"), reason="LibreOffice not installed")
def test_office(tmp_path: Path) -> None:
    (out,), report = job("office.to_pdf", make_docx(tmp_path / "a.docx"), {}, tmp_path)
    assert report.ok, report.warnings
    assert out.suffix == ".pdf"


@pytest.mark.skipif(not calibre.available(), reason="Calibre not installed")
@pytest.mark.parametrize("target", ["mobi", "pdf"])
def test_ebook(tmp_path: Path, target: str) -> None:
    (out,), _ = job("ebook.convert", make_epub(tmp_path / "a.epub"), {"target": target}, tmp_path)
    assert out.stat().st_size > 1000


@needs_pandoc
def test_document_to_ebook(tmp_path: Path) -> None:
    src = tmp_path / "a.md"
    src.write_text("# Chương 1\n\nCộng hòa xã hội chủ nghĩa Việt Nam\n", encoding="utf-8")
    (out,), _ = job("ebook.from_document", src, {}, tmp_path)
    assert out.suffix == ".epub"


@needs_tesseract
def test_ocr(tmp_path: Path) -> None:
    src = scan_pdf(tmp_path / "scan.pdf", [text_image()])
    (out,), _ = job("ocr.pdf", src, {"language": "vie"}, tmp_path)
    assert len(page_texts(out)[0]) > 20


@pytest.mark.skipif(not ffmpeg.available(), reason="FFmpeg not installed")
def test_media(tmp_path: Path) -> None:
    (out,), _ = job("media.to_gif", clip(tmp_path / "a.mp4"), {}, tmp_path)
    assert out.read_bytes()[:3] == b"GIF"


@pytest.mark.skipif(
    not (ghostscript.available() and verapdf.available()), reason="PDF/A tools not installed"
)
def test_pdfa(tmp_path: Path) -> None:
    src = make_pdf(tmp_path / "a.pdf", ["Plain text page"])
    _, report = job("pdf.to_pdfa", src, {}, tmp_path)
    assert report.ok, report.warnings


@needs_model
def test_ai(tmp_path: Path) -> None:
    src = make_photo(tmp_path / "a.png")
    (out,), _ = job("image.remove_background", src, {"model": "fast"}, tmp_path)
    assert out.stat().st_size > 1000


@needs_landlock
def test_preview_is_locked_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KONVERT_JOB_ISOLATION", "required")
    assert preview.render("pdf", make_pdf(tmp_path / "a.pdf", 1), 100)[:4] == b"\x89PNG"


# --- the conversation between worker and job -------------------------------------------------------
def test_errors_and_progress_come_back(tmp_path: Path) -> None:
    src = tmp_path / "a.txt"
    src.write_text("x")
    seen: list[tuple[float, str]] = []
    ctx = JobContext(
        "j", tmp_path / "j" / ".work", tmp_path / "j", report=lambda f, m: seen.append((f, m))
    )
    params = {"steps": 2, "delay_ms": 0}
    outputs, report = isolation.run(load_plugins(), "_debug.echo", [src], params, ctx)
    assert [p.name for p in outputs] == ["echo_a.txt"] and report.ok
    assert seen == [(0.5, "Step 1/2"), (1.0, "Step 2/2")]
    with pytest.raises(OperationFailed, match=r"Simulated failure\."):
        isolation.run(load_plugins(), "_debug.echo", [src], {**params, "fail": True}, ctx)


@pytest.mark.parametrize("name", ["../secret", "/etc/passwd", "missing", "", "folder", ".."])
def test_only_plain_files_in_the_job_folder_are_accepted(tmp_path: Path, name: str) -> None:
    (tmp_path / "secret").write_text("x")
    (tmp_path / "job" / "folder").mkdir(parents=True)
    with pytest.raises(isolation.JobCrashed):
        isolation._outputs([name], tmp_path / "job")


@pytest.mark.skipif(sys.platform == "win32", reason="links need extra rights on Windows")
def test_a_link_is_not_accepted_as_a_result(tmp_path: Path) -> None:
    (tmp_path / "secret").write_text("x")
    (tmp_path / "job").mkdir()
    (tmp_path / "job" / "out.pdf").symlink_to(tmp_path / "secret")
    with pytest.raises(isolation.JobCrashed):
        isolation._outputs(["out.pdf"], tmp_path / "job")


def test_the_job_is_not_told_where_the_database_is(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KONVERT_REDIS_URL", "redis://:password@host/0")
    env = isolation._environment(Path("x"))
    assert not {"KONVERT_REDIS_URL", "KONVERT_DATABASE_URL", "KONVERT_DATA_DIR"} & set(env)


@pytest.mark.skipif(sys.platform == "win32", reason="Unix sockets")
def test_only_old_office_sockets_are_removed(tmp_path: Path) -> None:
    prefix = f"OSL_PIPE_{os.getuid()}_"  # type: ignore[attr-defined, unused-ignore]
    with contextlib.chdir(tmp_path):  # socket paths have a short maximum length
        for name in (prefix + "old", prefix + "new", "other"):
            with socket.socket(socket.AF_UNIX) as s:  # type: ignore[attr-defined, unused-ignore]
                s.bind(name)
    (tmp_path / (prefix + "file")).write_text("not a socket")
    for name in (prefix + "old", prefix + "file", "other"):
        os.utime(tmp_path / name, (0, 0))
    isolation._remove_old_sockets(tmp_path)
    assert {p.name for p in tmp_path.iterdir()} == {prefix + "new", prefix + "file", "other"}


def test_required_refuses_without_landlock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "job_isolation", "required")
    monkeypatch.setattr(sandbox, "abi", lambda: 0)
    with pytest.raises(KonvertError, match="not set up"):
        job("pdf.rotate", make_pdf(tmp_path / "a.pdf", 1), {}, tmp_path)


def test_job_process_stops_with_the_time_limit(tmp_path: Path) -> None:
    """Celery's time limit is an exception raised in the worker while it waits for the job."""

    class TimeUp(Exception):
        pass

    def stop(_f: float, _m: str) -> None:
        raise TimeUp

    src = tmp_path / "a.txt"
    src.write_text("x")
    ctx = JobContext("j", tmp_path / "j" / ".work", tmp_path / "j", report=stop)
    started = time.monotonic()
    with pytest.raises(TimeUp):
        isolation.run(load_plugins(), "_debug.echo", [src], {"steps": 60, "delay_ms": 1000}, ctx)
    assert time.monotonic() - started < 30


@pytest.mark.skipif(sys.platform != "linux", reason="uses a Linux parent-death signal")
def test_job_stops_when_the_worker_is_killed(tmp_path: Path) -> None:
    """Cancelling a job kills the worker process, which must not leave the job running."""
    src = tmp_path / "a.txt"
    src.write_text("x")
    script = f"""
        from pathlib import Path
        from core import isolation
        from core.registry import JobContext, load_plugins
        tmp = Path({str(tmp_path)!r})
        ctx = JobContext("j", tmp / "j" / ".work", tmp / "j", report=lambda f, m: print(m, flush=True))
        isolation.run(load_plugins(), "_debug.echo", [tmp / "a.txt"], dict(steps=100, delay_ms=500), ctx)
    """
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).parents[1])}
    worker = subprocess.Popen(  # noqa: S603
        [sys.executable, "-c", textwrap.dedent(script)], stdout=subprocess.PIPE, env=env
    )
    assert worker.stdout is not None
    worker.stdout.readline()  # the job is running now
    children = Path(f"/proc/{worker.pid}/task/{worker.pid}/children").read_text().split()
    assert len(children) == 1
    worker.kill()
    worker.wait()
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        with contextlib.suppress(FileNotFoundError):
            if "State:\tZ" not in Path(f"/proc/{children[0]}/status").read_text():
                time.sleep(0.1)
                continue
        return
    pytest.fail("the job is still running")
