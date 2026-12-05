"""Test setup: temp data dir, SQLite file, a real Redis (started here if none is running)."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

_TMP = Path(tempfile.mkdtemp(prefix="konvert-test-"))
_REDIS_PORT = int(os.environ.get("KONVERT_TEST_REDIS_PORT", "6390"))

os.environ["KONVERT_DATA_DIR"] = str(_TMP / "data")
os.environ["KONVERT_DATABASE_URL"] = f"sqlite:///{_TMP}/test.db"
os.environ["KONVERT_REDIS_URL"] = os.environ.get(
    "KONVERT_TEST_REDIS_URL", f"redis://127.0.0.1:{_REDIS_PORT}/0"
)
os.environ["KONVERT_ENABLE_DEBUG_PLUGINS"] = "true"
os.environ["KONVERT_CHUNK_SIZE"] = "65536"
os.environ["KONVERT_RATE_LIMIT_PER_MINUTE"] = "100000"


def _redis_up(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


@pytest.fixture(scope="session", autouse=True)
def _services() -> Iterator[None]:
    proc = None
    if "KONVERT_TEST_REDIS_URL" not in os.environ and not _redis_up(_REDIS_PORT):
        proc = subprocess.Popen(  # noqa: S603
            ["redis-server", "--port", str(_REDIS_PORT), "--save", "", "--appendonly", "no"],  # noqa: S607
            stdout=subprocess.DEVNULL,
        )
        for _ in range(50):
            if _redis_up(_REDIS_PORT):
                break
            time.sleep(0.1)

    from core.db import Base, get_engine
    from core.registry import load_plugins
    from worker.celery_app import app as celery_app

    Base.metadata.create_all(get_engine())
    load_plugins()
    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = False
    yield
    if proc:
        proc.terminate()
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture
def client() -> Iterator[TestClient]:  # noqa: F821
    from fastapi.testclient import TestClient

    from apps.api.main import app

    with TestClient(app) as c:
        yield c


def upload(client, data: bytes, name: str = "hello.txt") -> dict:  # type: ignore[no-untyped-def]
    """Helper: run the full chunked upload and return the file info."""
    r = client.post("/api/uploads", json={"filename": name, "size": len(data)})
    assert r.status_code == 200, r.text
    meta = r.json()
    size = meta["chunk_size"]
    for i in range(meta["total_chunks"]):
        part = data[i * size : (i + 1) * size]
        assert (
            client.put(f"/api/uploads/{meta['upload_id']}/chunks/{i}", content=part).status_code
            == 204
        )
    r = client.post(f"/api/uploads/{meta['upload_id']}/complete")
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def small_chunks(monkeypatch: pytest.MonkeyPatch) -> None:
    """1 KiB chunks so tests can exercise multi-chunk uploads with tiny payloads."""
    from core.config import get_settings

    monkeypatch.setattr(get_settings(), "chunk_size", 1024)
