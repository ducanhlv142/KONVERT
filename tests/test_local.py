"""KONVERT on one computer: no Redis, jobs in threads (worker/local.py, apps/local.py)."""

from __future__ import annotations

import json
import os
import subprocess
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


def test_jobs_do_not_go_through_celery(alone, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    """Its tasks are set up at the first call; of two first calls at once, one was lost."""

    def no(*_a: object, **_k: object) -> None:
        raise AssertionError("Celery was used")

    monkeypatch.setattr(type(tasks.run_job), "__call__", no)
    job = _start(alone, "_debug.echo", upload(alone, b"x")["file_id"])
    assert _wait(alone, job["id"], "succeeded", "failed")["status"] == "succeeded"


def test_a_job_that_cannot_be_run_does_not_wait_for_ever(  # type: ignore[no-untyped-def]
    alone, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_job_id: str) -> None:
        raise RuntimeError("no room")

    monkeypatch.setattr(local, "process", broken)
    job = _start(alone, "_debug.echo", upload(alone, b"x")["file_id"])
    assert "Processing failed" in _wait(alone, job["id"], "failed")["error"]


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
    monkeypatch.setattr(launcher, "_missing_data", list)
    monkeypatch.setattr(launcher, "ENGINES", [
        ("Ghostscript", ("gswin64c",), "PDF/A", (f"{{programs}}/gs/gs*/bin/gswin64c{ending}",)),
        ("Pandoc", ("pandoc",), "Markdown", ("{local}/Pandoc/pandoc.exe",)),
    ])  # fmt: skip
    assert launcher.find_engines() == [("Pandoc", "Markdown")]
    first, *rest = os.environ["PATH"].split(os.pathsep)
    assert Path(first).name == "own"  # what the person set up comes first
    assert [Path(p).parent.name for p in rest] == ["gs10.08.1"]


def test_the_folder_of_the_project_is_searched_and_gaps_are_named(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ending = ".exe" if sys.platform == "win32" else ""
    here = tmp_path / "engines"
    program = tmp_path / "bin" / f"tesseract{ending}"
    program.parent.mkdir()
    program.write_bytes(b"")
    program.chmod(0o755)
    monkeypatch.setattr(launcher, "HERE", here)
    monkeypatch.setattr(launcher, "ROOT", tmp_path)
    monkeypatch.setattr(launcher, "ENGINES", [e for e in launcher.ENGINES if "dwg2dxf" in e[1]])
    monkeypatch.setattr(os, "environ", dict(os.environ))
    os.environ |= {
        "PATH": str(program.parent),
        "PROGRAMFILES": str(tmp_path / "no"),
        "PROGRAMFILES(X86)": "",
        "LOCALAPPDATA": str(tmp_path / "no"),
    }
    os.environ.pop("KONVERT_TESSDATA_DIR", None)
    os.environ.pop("KONVERT_MODELS_DIR", None)
    launcher.configure()
    names = " ".join(name for name, _use in launcher.find_engines())
    assert "LibreDWG" in names and "Tesseract" in names and "AI" in names

    for name in ("libredwg-0.15/dwg2dxf.exe", "tessdata/vie.traineddata", "models/u2net.onnx"):
        (here / name).parent.mkdir(parents=True)
        (here / name).write_bytes(b"")
    launcher.configure()
    assert launcher.find_engines() == []
    assert str(here / "libredwg-0.15") in os.environ["PATH"]


@pytest.mark.parametrize(
    ("alone", "reader", "offered"),
    [("true", False, False), ("true", True, True), ("false", False, True)],
)
def test_dwg_is_offered_only_when_it_can_be_read(
    alone: str, reader: bool, offered: bool, tmp_path: Path
) -> None:
    program = tmp_path / "dwg2dxf.exe"
    if reader:
        program.write_bytes(b"")
        program.chmod(0o755)
    code = (
        "import json; from core.registry import load_plugins;"
        "print(json.dumps({o['id']: o['inputs'] for o in load_plugins().describe()}))"
    )
    env = os.environ | {
        "KONVERT_LOCAL": alone,
        "KONVERT_DWG2DXF_CMD": str(program),
        "KONVERT_ODA_CMD": "no-such-program",
        "PROGRAMFILES": str(tmp_path),
    }
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, check=True)  # noqa: S603
    tools = json.loads(out.stdout)
    assert ("dwg" in tools["cad.dxf_convert"], "cad.dwg_to_dxf" in tools) == (offered, offered)
    assert "dxf" in tools["cad.dxf_convert"]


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
