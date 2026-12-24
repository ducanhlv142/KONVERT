from __future__ import annotations

import json
import time

from core.storage import get_storage
from tests.conftest import upload


def _wait(client, job_id: str, timeout: float = 5.0) -> dict:  # type: ignore[no-untyped-def]
    end = time.time() + timeout
    while time.time() < end:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("succeeded", "failed", "cancelled"):
            return job
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_health_and_operations(client) -> None:  # type: ignore[no-untyped-def]
    assert client.get("/api/health").json() == {"api": "ok", "redis": "ok", "db": "ok"}
    ops = client.get("/api/operations").json()
    echo = next(o for o in ops if o["id"] == "_debug.echo")
    assert "steps" in echo["params_schema"]["properties"]


def test_chunked_upload_roundtrip_and_resume(client, small_chunks) -> None:  # type: ignore[no-untyped-def]
    data = bytes(range(256)) * 20  # 5120 bytes -> 5 chunks of 1024
    meta = client.post("/api/uploads", json={"filename": "../x.bin", "size": len(data)}).json()
    assert meta["total_chunks"] == 5
    uid = meta["upload_id"]
    for i in (3, 0, 1):  # out of order, then "disconnect"
        assert (
            client.put(
                f"/api/uploads/{uid}/chunks/{i}", content=data[i * 1024 : (i + 1) * 1024]
            ).status_code
            == 204
        )
    assert client.post(f"/api/uploads/{uid}/complete").status_code == 409
    assert client.get(f"/api/uploads/{uid}").json()["received"] == [0, 1, 3]
    for i in (2, 4):
        client.put(f"/api/uploads/{uid}/chunks/{i}", content=data[i * 1024 : (i + 1) * 1024])
    info = client.post(f"/api/uploads/{uid}/complete").json()
    assert info["name"] == "x.bin" and info["size"] == len(data)
    assert "owner" not in info and "stored_name" not in info


def test_an_upload_can_be_stopped(client, small_chunks) -> None:  # type: ignore[no-untyped-def]
    up = client.post("/api/uploads", json={"filename": "big.bin", "size": 2500}).json()
    url = f"/api/uploads/{up['upload_id']}"
    assert client.put(f"{url}/chunks/0", content=b"0" * 1024).status_code == 204
    folder = get_storage().upload_dir(up["upload_id"])
    assert folder.is_dir()
    mine = dict(client.cookies)
    client.cookies.clear()
    assert client.delete(url).status_code == 404 and folder.is_dir()  # not somebody else's
    client.cookies = mine
    assert client.delete(url).status_code == 204
    assert not folder.exists() and client.delete(url).status_code == 404


def test_upload_validation(client, small_chunks) -> None:  # type: ignore[no-untyped-def]
    uid = client.post("/api/uploads", json={"filename": "a", "size": 2048}).json()["upload_id"]
    assert client.put(f"/api/uploads/{uid}/chunks/0", content=b"x" * 2000).status_code == 413
    assert client.put(f"/api/uploads/{uid}/chunks/0", content=b"x" * 10).status_code == 422
    assert client.put(f"/api/uploads/{uid}/chunks/9", content=b"x").status_code == 422
    assert client.post("/api/uploads", json={"filename": "a", "size": 10**12}).status_code == 413
    assert client.get("/api/uploads/not-a-real-id-0000000").status_code == 404


def test_job_flow_and_download(client) -> None:  # type: ignore[no-untyped-def]
    data = "Xin chào, Việt Nam".encode() * 200
    f = upload(client, data, "viet.txt")
    r = client.post(
        "/api/jobs",
        json={
            "operation_id": "_debug.echo",
            "file_ids": [f["file_id"]],
            "params": {"steps": 2, "delay_ms": 0},
        },
    )
    assert r.status_code == 201
    job = _wait(client, r.json()["id"])
    assert job["status"] == "succeeded" and job["progress"] == 1.0
    assert job["fidelity"]["ok"] is True
    dl = client.get(f"/api/jobs/{job['id']}/download")
    assert dl.content == data
    assert "echo_viet.txt" in dl.headers["content-disposition"]


def test_sse_replays_terminal_state(client) -> None:  # type: ignore[no-untyped-def]
    f = upload(client, b"abc")
    job = client.post(
        "/api/jobs",
        json={
            "operation_id": "_debug.echo",
            "file_ids": [f["file_id"]],
            "params": {"steps": 1, "delay_ms": 0},
        },
    ).json()
    with client.stream("GET", f"/api/jobs/{job['id']}/events") as resp:
        events = [json.loads(line[6:]) for line in resp.iter_lines() if line.startswith("data: ")]
    assert events[-1]["status"] == "succeeded"


def test_failed_job_hides_internals(client) -> None:  # type: ignore[no-untyped-def]
    f = upload(client, b"abc")
    job = client.post(
        "/api/jobs",
        json={
            "operation_id": "_debug.echo",
            "file_ids": [f["file_id"]],
            "params": {"steps": 3, "delay_ms": 0, "fail": True},
        },
    ).json()
    done = _wait(client, job["id"])
    assert done["status"] == "failed" and done["error"] == "Simulated failure."
    assert client.get(f"/api/jobs/{job['id']}/download").status_code == 409


def test_bad_requests(client) -> None:  # type: ignore[no-untyped-def]
    f = upload(client, b"abc")
    base = {"file_ids": [f["file_id"]]}
    assert client.post("/api/jobs", json={**base, "operation_id": "nope"}).status_code == 404
    assert (
        client.post(
            "/api/jobs", json={**base, "operation_id": "_debug.echo", "params": {"steps": 0}}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/jobs", json={"operation_id": "_debug.echo", "file_ids": ["x" * 22]}
        ).status_code
        == 404
    )


def test_isolation_between_browsers(client) -> None:  # type: ignore[no-untyped-def]
    from fastapi.testclient import TestClient

    from apps.api.main import app

    f = upload(client, b"private")
    job = client.post(
        "/api/jobs",
        json={
            "operation_id": "_debug.echo",
            "file_ids": [f["file_id"]],
            "params": {"steps": 1, "delay_ms": 0},
        },
    ).json()
    with TestClient(app) as other:
        assert other.get(f"/api/files/{f['file_id']}").status_code == 404
        assert other.get(f"/api/jobs/{job['id']}").status_code == 404
        assert other.get(f"/api/jobs/{job['id']}/download").status_code == 404
        assert other.delete(f"/api/jobs/{job['id']}").status_code == 404


def test_delete_job_removes_files(client) -> None:  # type: ignore[no-untyped-def]
    from core.storage import get_storage

    f = upload(client, b"bye")
    job = client.post(
        "/api/jobs",
        json={
            "operation_id": "_debug.echo",
            "file_ids": [f["file_id"]],
            "params": {"steps": 1, "delay_ms": 0},
        },
    ).json()
    _wait(client, job["id"])
    assert get_storage().job_dir(job["id"]).exists()
    assert client.delete(f"/api/jobs/{job['id']}").status_code == 204
    assert not get_storage().job_dir(job["id"]).exists()
    assert client.get(f"/api/jobs/{job['id']}/download").status_code == 409


def test_ttl_cleanup(client, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import os
    from datetime import timedelta

    from core.cleanup import cleanup_expired
    from core.config import get_settings
    from core.db import Job, session_scope, utcnow
    from core.storage import get_storage

    f = upload(client, b"ttl")
    job = client.post(
        "/api/jobs",
        json={
            "operation_id": "_debug.echo",
            "file_ids": [f["file_id"]],
            "params": {"steps": 1, "delay_ms": 0},
        },
    ).json()
    _wait(client, job["id"])
    storage = get_storage()
    past = time.time() - 7200
    for d in (storage.file_dir(f["file_id"]), storage.job_dir(job["id"])):
        os.utime(d, (past, past))
        for p in d.iterdir():
            os.utime(p, (past, past))
    with session_scope() as db:
        db.get(Job, job["id"]).expires_at = utcnow() - timedelta(seconds=1)  # type: ignore[union-attr]
    monkeypatch.setattr(get_settings(), "ttl_seconds", 3600)
    removed = cleanup_expired()
    assert f"jobs/{job['id']}" in removed and f"files/{f['file_id']}" in removed
    assert client.get(f"/api/jobs/{job['id']}").json()["status"] == "expired"
    assert client.get(f"/api/files/{f['file_id']}").status_code == 404


def test_cleanup_never_removes_inputs_of_active_jobs(client) -> None:  # type: ignore[no-untyped-def]
    import os

    from core.cleanup import cleanup_expired
    from core.db import Job, expiry_from_now, session_scope
    from core.storage import get_storage, new_id

    f = upload(client, b"busy")
    storage = get_storage()
    past = time.time() - 7200
    d = storage.file_dir(f["file_id"])
    os.utime(d, (past, past))
    for p in d.iterdir():
        os.utime(p, (past, past))
    with session_scope() as db:
        db.add(
            Job(
                id=new_id(),
                owner="o" * 24,
                operation_id="_debug.echo",
                input_file_ids=[f["file_id"]],
                status="running",
                expires_at=expiry_from_now(),
            )
        )
    cleanup_expired()
    assert d.exists()


def test_cleanup_expires_stuck_active_jobs(client) -> None:  # type: ignore[no-untyped-def]
    import os
    from datetime import timedelta

    from core.cleanup import cleanup_expired
    from core.db import Job, expiry_from_now, session_scope, utcnow
    from core.storage import get_storage, new_id

    f = upload(client, b"stuck")
    jid = new_id()
    with session_scope() as db:
        db.add(
            Job(
                id=jid,
                owner="o" * 24,
                operation_id="_debug.echo",
                input_file_ids=[f["file_id"]],
                status="queued",
                expires_at=expiry_from_now(),
            )
        )
    d = get_storage().file_dir(f["file_id"])
    past = time.time() - 7200
    os.utime(d, (past, past))
    for p in d.iterdir():
        os.utime(p, (past, past))
    with session_scope() as db:
        db.get(Job, jid).expires_at = utcnow() - timedelta(seconds=5)  # type: ignore[union-attr]
    cleanup_expired()
    assert not d.exists()
    with session_scope() as db:
        assert db.get(Job, jid).status == "failed"  # type: ignore[union-attr]


def test_only_uploading_starts_a_session(client) -> None:  # type: ignore[no-untyped-def]
    """The page asks for the history while the first file is on its way: one session, not two."""
    client.cookies.clear()
    history = client.get("/api/jobs")
    assert history.json() == [] and "set-cookie" not in history.headers
    begun = client.post("/api/uploads", json={"filename": "a.txt", "size": 1})
    assert begun.status_code == 200 and "konvert_sid=" in begun.headers["set-cookie"]
    again = client.post("/api/uploads", json={"filename": "b.txt", "size": 1})
    assert "set-cookie" not in again.headers
