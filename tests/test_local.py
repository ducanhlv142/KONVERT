"""KONVERT on one computer: no Redis, jobs in threads (worker/local.py, apps/local.py)."""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from apps import local as launcher
from core import isolation
from core.config import get_settings
from core.db import Job, expiry_from_now, session_scope
from tests.conftest import upload
from worker import local, tasks


@pytest.fixture
def alone(monkeypatch: pytest.MonkeyPatch, client) -> Iterator[object]:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(get_settings(), "local", True)
    monkeypatch.setattr(get_settings(), "redis_url", "redis://127.0.0.1:1/0")  # nobody is there
    yield client


def _start(client, op: str, file_id: str, params: dict | None = None) -> dict:  # type: ignore[no-untyped-def,type-arg]
    r = client.post(
        "/api/jobs", json={"operation_id": op, "file_ids": [file_id], "params": params or {}}
    )
    assert r.status_code == 201, r.text
    return r.json()


def _wait(client, job_id: str, *states: str) -> dict:  # type: ignore[no-untyped-def,type-arg]
    for _ in range(600):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in states:
            return job
        time.sleep(0.05)
    raise AssertionError(job)


def test_a_job_runs_and_is_followed_without_redis(alone) -> None:  # type: ignore[no-untyped-def]
    assert alone.get("/api/health").json() == {"api": "ok", "db": "ok"}
    info = upload(alone, "Phở".encode(), "a.txt")
    job = _start(alone, "_debug.echo", info["file_id"])
    seen = []
    with alone.stream("GET", f"/api/jobs/{job['id']}/events") as answer:
        for line in answer.iter_lines():
            if line.startswith("data: "):
                seen.append(json.loads(line[6:])["status"])
    assert seen[-1] == "succeeded", seen
    assert alone.get(f"/api/jobs/{job['id']}/download").content == "Phở".encode()


@pytest.fixture
def endless(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> dict[str, isolation.subprocess.Popen[bytes]]:
    """Jobs whose process never answers, and with one more process below it, like an engine."""
    children: dict[str, isolation.subprocess.Popen[bytes]] = {}
    popen = isolation.subprocess.Popen
    below = (
        "import pathlib,subprocess,sys,time;"
        "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)'],stdout=subprocess.DEVNULL);"
        f"pathlib.Path({str(tmp_path / 'engine')!r}).write_text(str(p.pid));time.sleep(60)"
    )

    def start(command: list[str], **options: object) -> isolation.subprocess.Popen[bytes]:
        if command[1:] == ["-m", "core.isolation"]:
            children["job"] = popen([sys.executable, "-c", below], **options)
            return children["job"]
        return popen(command, **options)

    monkeypatch.setattr(isolation.subprocess, "Popen", start)
    return children


def test_a_running_job_can_be_cancelled(alone, endless, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    info = upload(alone, b"x", "a.txt")
    job = _start(alone, "_debug.echo", info["file_id"])
    _wait(alone, job["id"], "running")
    engine = tmp_path / "engine"
    while not (engine.exists() and engine.read_text()):
        time.sleep(0.02)
    assert alone.delete(f"/api/jobs/{job['id']}").status_code == 204
    assert endless["job"].poll() is not None  # already, not some time later
    if sys.platform == "win32":  # elsewhere the job itself stops its engine (core/isolation.py)
        found = isolation.subprocess.run(
            ["tasklist", "/FI", f"PID eq {engine.read_text()}"], capture_output=True, text=True
        )
        assert engine.read_text() not in found.stdout
    assert not (Path(get_settings().data_dir) / "jobs" / job["id"]).exists()
    time.sleep(0.3)  # the thread must not call the cancelled job a failure
    assert alone.get(f"/api/jobs/{job['id']}").json()["status"] == "cancelled"


def test_a_job_that_takes_too_long_is_stopped(  # type: ignore[no-untyped-def]
    alone, endless, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "job_time_limit", 2)
    info = upload(alone, b"x", "a.txt")
    job = _wait(alone, _start(alone, "_debug.echo", info["file_id"])["id"], "failed", "succeeded")
    assert job["error"] == "Processing took too long and was stopped."
    assert endless["job"].poll() is not None


def test_jobs_of_the_last_time_are_given_up(client) -> None:  # type: ignore[no-untyped-def]
    with session_scope() as db:
        for state in ("queued", "running", "succeeded"):
            db.add(Job(id=f"old-{state}", owner="o" * 32, operation_id="_debug.echo", params={},
                       input_file_ids=[], status=state, outputs=[], expires_at=expiry_from_now()))  # fmt: skip
    assert local.give_up_old_jobs() >= 2
    with session_scope() as db:
        states = {s: db.get(Job, f"old-{s}").status for s in ("queued", "running", "succeeded")}  # type: ignore[union-attr]
        assert states == {"queued": "failed", "running": "failed", "succeeded": "succeeded"}
        assert "run it again" in (db.get(Job, "old-running").error or "")  # type: ignore[union-attr]
    tasks.run_job("old-queued")  # a late start changes nothing
    with session_scope() as db:
        assert db.get(Job, "old-queued").status == "failed"  # type: ignore[union-attr]


def test_installed_programs_are_found(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ending = ".exe" if sys.platform == "win32" else ""
    for name in ("gs/gs10.02.1/bin/gswin64c", "gs/gs10.08.1/bin/gswin64c"):
        program = tmp_path / f"{name}{ending}"
        program.parent.mkdir(parents=True)
        program.write_bytes(b"")
        program.chmod(0o755)
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path))
    monkeypatch.setenv("PROGRAMFILES(X86)", "")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "nothing"))
    monkeypatch.setenv("PATH", str(tmp_path / "own"))
    monkeypatch.setattr(launcher, "ENGINES", [
        ("Ghostscript", ("gswin64c",), "PDF/A", (f"{{programs}}/gs/gs*/bin/gswin64c{ending}",)),
        ("Pandoc", ("pandoc",), "Markdown", ("{local}/Pandoc/pandoc.exe",)),
    ])  # fmt: skip
    assert launcher.find_engines() == [("Pandoc", "Markdown")]
    first, *rest = os.environ["PATH"].split(os.pathsep)
    assert Path(first).name == "own"  # what the person set up comes first
    assert [Path(p).parent.name for p in rest] == ["gs10.08.1"]


def test_the_page_is_built_again_after_a_change(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(launcher, "ROOT", tmp_path)
    monkeypatch.setattr(launcher, "WEB", tmp_path)
    monkeypatch.setattr(launcher, "BUILT", tmp_path / ".next" / "konvert-local")
    page = tmp_path / "app" / "page.tsx"
    for folder in ("app", ".next", "data"):
        (tmp_path / folder).mkdir()
    page.write_text("x")
    monkeypatch.setattr(launcher, "_next", lambda *_: [sys.executable, "-c", "raise SystemExit(1)"])
    assert launcher.page_is_old()  # never built
    assert not launcher.build_page()
    assert launcher.page_is_old()  # not finished
    os.utime(page, (1000, 1000))
    monkeypatch.setattr(launcher, "_next", lambda *_: [sys.executable, "-c", "print('ok')"])
    assert launcher.build_page()
    assert not launcher.page_is_old()
    os.utime(page)  # changed after the build
    os.utime(launcher.BUILT, (2000, 2000))
    assert launcher.page_is_old()


def test_the_double_click_file_suits_windows() -> None:
    text = (Path(launcher.ROOT) / "KONVERT.bat").read_bytes()
    assert not text.startswith(b"\xef\xbb\xbf")  # cmd would read a BOM as a command
    assert b"-m apps.local" in text and text.isascii() is False
    if sys.platform == "win32":
        assert text.count(b"\n") == text.count(b"\r\n")
