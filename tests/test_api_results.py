"""Looking at a result before it is downloaded."""

from __future__ import annotations

import io
import re
import shutil
import wave
from pathlib import Path

import pytest
from PIL import Image

from tests import imgkit
from tests.conftest import upload
from tests.test_api_pdf import _job, _upload_pdf


def _wav() -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(8000)
        sound.writeframes(b"\0\1" * 8000)
    return out.getvalue()


def test_pictures_and_pages_can_be_looked_at(client, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    png = upload(client, imgkit.make(tmp_path / "ảnh.png", "PNG").read_bytes(), "ảnh.png")
    job = _job(client, "image.convert", [png], {"target": "webp"})
    (out,) = client.get(f"/api/jobs/{job['id']}/outputs").json()
    size = len(client.get(f"/api/jobs/{job['id']}/download").content)
    assert out == {"name": "ảnh.webp", "size": size}
    for _ in range(2):  # the second time from the cache
        r = client.get(f"/api/jobs/{job['id']}/preview", params={"name": "ảnh.webp", "w": 50})
        assert r.status_code == 200 and r.headers["content-type"] == "image/png"
        assert Image.open(io.BytesIO(r.content)).width <= 50

    job = _job(client, "pdf.rotate", [_upload_pdf(client, tmp_path, "a.pdf")], {"angle": 90})
    name = job["outputs"][0]
    r = client.get(f"/api/jobs/{job['id']}/preview", params={"name": name, "w": 300})
    page = Image.open(io.BytesIO(r.content))
    assert page.width == 300 and page.width > page.height  # a page on its side
    # Looking at it does not add anything to the results.
    assert client.get(f"/api/jobs/{job['id']}").json()["outputs"] == [name]
    assert client.get(f"/api/jobs/{job['id']}/download").content[:5] == b"%PDF-"


def test_text_is_only_ever_text(client) -> None:  # type: ignore[no-untyped-def]
    table = upload(client, "tên,ghi chú\nẤn,<script>alert(1)</script>\n".encode(), "a.csv")
    job = _job(client, "data.convert", [table], {"target": "html"})
    r = client.get(f"/api/jobs/{job['id']}/preview", params={"name": job["outputs"][0]})
    assert r.status_code == 200 and "Ấn" in r.text
    assert r.headers["content-type"] == "text/plain; charset=utf-8"
    assert r.headers["x-content-type-options"] == "nosniff"

    rows = "tên\n" + "Đỗ Thị Hằng\n" * 5000
    job = _job(client, "data.convert", [upload(client, rows.encode(), "b.csv")], {"target": "csv"})
    r = client.get(f"/api/jobs/{job['id']}/preview", params={"name": job["outputs"][0]})
    assert 5000 < len(r.content) <= 6000 and "\ufffd" not in r.text  # cut, but not inside a letter


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg not installed")
def test_sound_is_played_in_parts(client) -> None:  # type: ignore[no-untyped-def]
    job = _job(client, "media.convert_audio", [upload(client, _wav(), "a.wav")], {"target": "flac"})
    r = client.get(
        f"/api/jobs/{job['id']}/preview",
        params={"name": job["outputs"][0]},
        headers={"Range": "bytes=0-3"},
    )
    assert (r.status_code, r.content) == (206, b"fLaC")
    assert r.headers["content-type"] == "audio/flac"
    assert "attachment" not in r.headers.get("content-disposition", "")


def test_what_cannot_be_shown(client, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    png = upload(client, imgkit.make(tmp_path / "a.png", "PNG").read_bytes(), "a.png")
    job = _job(client, "archive.pack", [png], {"target": "zip"})
    url = f"/api/jobs/{job['id']}/preview"
    assert client.get(url, params={"name": job["outputs"][0]}).status_code == 409
    for name in ("b.zip", "../../files", "..", ".previews", ""):
        assert client.get(url, params={"name": name}).status_code == 404
    assert client.get(url).status_code == 422

    locked = _job(
        client, "pdf.protect", [_upload_pdf(client, tmp_path, "a.pdf")], {"user_password": "bí mật"}
    )
    r = client.get(
        f"/api/jobs/{locked['id']}/preview", params={"name": locked["outputs"][0], "w": 80}
    )
    assert r.status_code in (409, 422)


def test_results_are_private(client, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    from fastapi.testclient import TestClient

    png = upload(client, imgkit.make(tmp_path / "a.png", "PNG").read_bytes(), "a.png")
    job = _job(client, "image.convert", [png], {"target": "jpg"})
    with TestClient(client.app) as other:
        for path in ("outputs", "preview?name=a.jpg"):
            assert other.get(f"/api/jobs/{job['id']}/{path}").status_code == 404
    client.delete(f"/api/jobs/{job['id']}")
    assert client.get(f"/api/jobs/{job['id']}/outputs").status_code == 409


def test_the_page_and_the_server_agree_on_what_can_be_shown() -> None:
    from apps.api.routes import files, jobs

    page = (Path(__file__).parents[1] / "apps/web/lib/look.ts").read_text("utf-8")
    kinds = page[page.index("KINDS") : page.index("};")]
    named = set(re.findall(r"[a-z0-9]+", " ".join(re.findall(r'"([^"]+)"', kinds))))
    drawn = {"pdf", "svg", *files.PREVIEW_IMAGE_EXTS}
    assert named - {" "} == jobs._TEXT_EXTS | set(jobs._MEDIA_TYPES) | drawn
