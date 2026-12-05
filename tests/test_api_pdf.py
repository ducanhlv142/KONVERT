from __future__ import annotations

from pathlib import Path

import pikepdf

from tests.conftest import upload
from tests.pdfkit import make_pdf, nfc, page_texts
from tests.test_api import _wait


def _upload_pdf(client, tmp_path: Path, name: str, pages: int = 3, **kw) -> dict:  # type: ignore[no-untyped-def]
    return upload(client, make_pdf(tmp_path / name, pages, **kw).read_bytes(), name)


def _job(client, op: str, files: list[dict], params: dict | None = None) -> dict:  # type: ignore[no-untyped-def]
    r = client.post(
        "/api/jobs",
        json={
            "operation_id": op,
            "file_ids": [f["file_id"] for f in files],
            "params": params or {},
        },
    )
    assert r.status_code == 201, r.text
    return _wait(client, r.json()["id"], timeout=15)


def test_pdf_upload_reports_pages_and_type(client, tmp_path) -> None:  # type: ignore[no-untyped-def]
    f = _upload_pdf(client, tmp_path, "báo cáo.pdf", 4)
    assert (f["extension"], f["pages"], f["encrypted"], f["mime"]) == (
        "pdf",
        4,
        False,
        "application/pdf",
    )
    assert f["name"] == "báo cáo.pdf"


def test_thumbnail_endpoint(client, tmp_path) -> None:  # type: ignore[no-untyped-def]
    f = _upload_pdf(client, tmp_path, "t.pdf", 2)
    r = client.get(f"/api/files/{f['file_id']}/pages/2/thumb?w=120")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert r.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert client.get(f"/api/files/{f['file_id']}/pages/3/thumb").status_code == 404
    assert client.get(f"/api/files/{f['file_id']}/pages/1/thumb?w=5000").status_code == 422
    txt = upload(client, b"hello", "a.txt")
    assert client.get(f"/api/files/{txt['file_id']}/pages/1/thumb").status_code == 409


def test_thumbnail_requires_ownership_and_blocks_encrypted(client, tmp_path) -> None:  # type: ignore[no-untyped-def]
    from fastapi.testclient import TestClient

    from apps.api.main import app

    src = make_pdf(tmp_path / "e.pdf", 1)
    locked = tmp_path / "locked.pdf"
    with pikepdf.open(src) as pdf:
        pdf.save(locked, encryption=pikepdf.Encryption(user="x", owner="y"))
    f = upload(client, locked.read_bytes(), "locked.pdf")
    assert f["encrypted"] is True and f["pages"] is None
    assert client.get(f"/api/files/{f['file_id']}/pages/1/thumb").status_code == 409
    with TestClient(app) as other:
        assert other.get(f"/api/files/{f['file_id']}/pages/1/thumb").status_code == 404


def test_organize_job_end_to_end(client, tmp_path) -> None:  # type: ignore[no-untyped-def]
    f = _upload_pdf(client, tmp_path, "o.pdf", 4)
    job = _job(client, "pdf.organize", [f], {"pages": [{"page": 3}, {"page": 1, "rotate": 90}]})
    assert job["status"] == "succeeded" and job["fidelity"]["ok"], job
    out = tmp_path / "out.pdf"
    out.write_bytes(client.get(f"/api/jobs/{job['id']}/download").content)
    assert [t.split(":")[0] for t in page_texts(out)] == ["Trang 3", "Trang 1"]


def test_merge_needs_two_files_and_checks_types(client, tmp_path) -> None:  # type: ignore[no-untyped-def]
    a = _upload_pdf(client, tmp_path, "a.pdf", 1)
    r = client.post(
        "/api/jobs", json={"operation_id": "pdf.merge", "file_ids": [a["file_id"]], "params": {}}
    )
    assert r.status_code == 422 and "2+" in r.json()["detail"]
    txt = upload(client, b"hello", "a.txt")
    r = client.post(
        "/api/jobs",
        json={
            "operation_id": "pdf.merge",
            "file_ids": [a["file_id"], txt["file_id"]],
            "params": {},
        },
    )
    assert r.status_code == 422 and "a.txt" in r.json()["detail"]
    b = _upload_pdf(client, tmp_path, "b.pdf", 2)
    job = _job(client, "pdf.merge", [a, b])
    assert job["status"] == "succeeded" and job["outputs"] == ["merged.pdf"]


def test_split_multi_output_downloads_zip(client, tmp_path) -> None:  # type: ignore[no-untyped-def]
    import io
    import zipfile

    f = _upload_pdf(client, tmp_path, "s.pdf", 4)
    job = _job(client, "pdf.split", [f], {"mode": "each_page"})
    assert len(job["outputs"]) == 4
    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/jobs/{job['id']}/download").content))
    assert sorted(z.namelist()) == job["outputs"]
    one = client.get(f"/api/jobs/{job['id']}/download", params={"name": job["outputs"][0]})
    assert one.status_code == 200 and one.content.startswith(b"%PDF")


def test_passwords_are_scrubbed_from_the_database(client, tmp_path) -> None:  # type: ignore[no-untyped-def]
    from core.db import Job, session_scope

    f = _upload_pdf(client, tmp_path, "p.pdf", 1)
    job = _job(client, "pdf.protect", [f], {"user_password": "bí-mật-123", "allow_copy": False})
    assert job["status"] == "succeeded"
    with session_scope() as db:
        params = db.get(Job, job["id"]).params  # type: ignore[union-attr]
    assert params["user_password"] == "***" and params["allow_copy"] is False
    # and a wrong-password failure is scrubbed too
    locked = tmp_path / "locked.pdf"
    locked.write_bytes(client.get(f"/api/jobs/{job['id']}/download").content)
    lf = upload(client, locked.read_bytes(), "locked.pdf")
    bad = _job(client, "pdf.unlock", [lf], {"password": "sai-mat-khau"})
    assert bad["status"] == "failed" and bad["error"] == "Wrong password."
    with session_scope() as db:
        assert db.get(Job, bad["id"]).params["password"] == "***"  # type: ignore[union-attr]


def test_vietnamese_survives_a_full_chain(client, tmp_path) -> None:  # type: ignore[no-untyped-def]
    """upload → merge → number → compress, all through the API; text keeps its diacritics."""
    a = _upload_pdf(client, tmp_path, "a.pdf", ["Phở bò – Hà Nội"], fonts=True)
    b = _upload_pdf(client, tmp_path, "b.pdf", ["Bún chả Đà Nẵng"], fonts=True)
    cur = _job(client, "pdf.merge", [a, b])
    for op, params in (
        ("pdf.page_numbers", {"template": "Trang {n}"}),
        ("pdf.compress", {"level": "lossless"}),
    ):
        data = client.get(f"/api/jobs/{cur['id']}/download").content
        nxt = upload(client, data, "step.pdf")
        cur = _job(client, op, [nxt], params)
        assert cur["status"] == "succeeded", cur
    final = tmp_path / "final.pdf"
    final.write_bytes(client.get(f"/api/jobs/{cur['id']}/download").content)
    assert page_texts(final) == [nfc("Phở bò – Hà Nội Trang 1"), nfc("Bún chả Đà Nẵng Trang 2")]
