from __future__ import annotations

import io
import zipfile
from pathlib import Path

from PIL import Image

from tests import imgkit
from tests.conftest import upload
from tests.test_api_pdf import _job, _upload_pdf


def _img(client, tmp_path: Path, name: str, fmt: str, **kw) -> dict:  # type: ignore[no-untyped-def]
    return upload(client, imgkit.make(tmp_path / name, fmt, **kw).read_bytes(), name)


def test_image_upload_is_detected(client, tmp_path) -> None:  # type: ignore[no-untyped-def]
    for name, fmt, ext in [
        ("a.jpg", "JPEG", "jpg"),
        ("b.webp", "WEBP", "webp"),
        ("c.avif", "AVIF", "avif"),
        ("d.heic", "HEIF", "heic"),
    ]:
        f = _img(client, tmp_path, name, fmt)
        assert f["extension"] == ext, f
    svg = upload(client, b'<svg xmlns="http://www.w3.org/2000/svg" width="4" height="4"/>', "x.svg")
    assert svg["extension"] == "svg"


def test_batch_convert_downloads_zip(client, tmp_path) -> None:  # type: ignore[no-untyped-def]
    files = [_img(client, tmp_path, f"ảnh {i}.png", "PNG") for i in range(3)]
    job = _job(client, "image.convert", files, {"target": "webp"})
    assert job["status"] == "succeeded", job
    assert len(job["outputs"]) == 3 and job["fidelity"]["ok"]
    r = client.get(f"/api/jobs/{job['id']}/download")
    assert r.status_code == 200
    names = sorted(zipfile.ZipFile(io.BytesIO(r.content)).namelist())
    assert names == ["ảnh 0.webp", "ảnh 1.webp", "ảnh 2.webp"]


def test_batch_reports_which_file_failed(client, tmp_path) -> None:  # type: ignore[no-untyped-def]
    good = _img(client, tmp_path, "ok.png", "PNG")
    bad = upload(client, b"\x89PNG\r\n\x1a\n" + b"x" * 80, "bad.png")
    job = _job(client, "image.rotate", [good, bad], {"angle": 90})
    assert job["status"] == "failed" and "bad.png" in job["error"], job


def test_same_names_do_not_overwrite_in_batch(client, tmp_path) -> None:  # type: ignore[no-untyped-def]
    a = _img(client, tmp_path, "x.png", "PNG")
    b = _img(client, tmp_path, "x.png", "PNG", size=(100, 100))
    job = _job(client, "image.flip", [a, b])
    r = client.get(f"/api/jobs/{job['id']}/download")
    assert len(zipfile.ZipFile(io.BytesIO(r.content)).namelist()) == 2


def test_operation_list_filters_by_image_input(client, tmp_path) -> None:  # type: ignore[no-untyped-def]
    ops = {o["id"]: o for o in client.get("/api/operations").json()}
    assert ops["image.rotate"]["per_file"] is True and ops["image.rotate"]["title_vi"] == "Xoay ảnh"
    assert ops["image.to_pdf"]["max_inputs"] is None


def test_preview_endpoint(client, tmp_path) -> None:  # type: ignore[no-untyped-def]
    jpg = _img(client, tmp_path, "p.jpg", "JPEG", size=(800, 600), orientation=6)
    r = client.get(f"/api/files/{jpg['file_id']}/preview?w=100")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    with Image.open(io.BytesIO(r.content)) as im:
        assert im.width <= 100 and im.height > im.width  # orientation applied
    pdf = _upload_pdf(client, tmp_path, "p.pdf", 1)
    assert client.get(f"/api/files/{pdf['file_id']}/preview").status_code == 200
    svg = upload(
        client,
        b'<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40"><rect width="40" height="40"/></svg>',
        "s.svg",
    )
    assert client.get(f"/api/files/{svg['file_id']}/preview").status_code == 200
    txt = upload(client, b"hello", "a.txt")
    assert client.get(f"/api/files/{txt['file_id']}/preview").status_code == 409
    assert client.get(f"/api/files/{jpg['file_id']}/preview?w=5000").status_code == 422


def test_preview_is_private_to_owner(client, tmp_path) -> None:  # type: ignore[no-untyped-def]
    from fastapi.testclient import TestClient

    from apps.api.main import app

    jpg = _img(client, tmp_path, "p.jpg", "JPEG")
    with TestClient(app) as other:
        assert other.get(f"/api/files/{jpg['file_id']}/preview").status_code == 404
