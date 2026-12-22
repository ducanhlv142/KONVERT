"""Phase 7: isolation of previews, zip-bomb limits, resource-limited child processes."""

from __future__ import annotations

import io
import sys
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from core.adapters import mupdf, preview, proc
from core.config import get_settings
from core.errors import OperationFailed, ValidationFailed
from core.ziplimits import check_zip
from tests.conftest import upload
from tests.pdfkit import make_pdf


def _zip(path: Path, entries: dict[str, bytes], level: int = zipfile.ZIP_DEFLATED) -> Path:
    with zipfile.ZipFile(path, "w", level) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return path


# --- previews in a child process --------------------------------------------------------------
def test_pdf_preview_is_identical_to_rendering_in_process(tmp_path: Path) -> None:
    pdf = make_pdf(tmp_path / "a.pdf", ["Cộng hòa xã hội", "Tự do – Hạnh phúc"], fonts=True)
    assert preview.render("pdf", pdf, 200, 1) == mupdf.render_page_png(pdf, 1, 200)


def test_image_and_svg_previews(tmp_path: Path) -> None:
    png = tmp_path / "p.png"
    Image.new("RGB", (400, 300), (200, 30, 30)).save(png)
    out = Image.open(io.BytesIO(preview.render("image", png, 100)))
    assert out.width == 100 and out.getpixel((10, 10)) == (200, 30, 30)
    svg = tmp_path / "s.svg"
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="80" height="40"><rect width="80" height="40" fill="blue"/></svg>'
    )
    assert Image.open(io.BytesIO(preview.render("svg", svg, 60))).width == 60


def test_damaged_file_gives_a_clean_message_not_a_trace(tmp_path: Path) -> None:
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.7\nnot really")
    with pytest.raises(OperationFailed, match="not a valid PDF"):
        preview.render("pdf", bad, 100, 0)
    junk = tmp_path / "junk.png"
    junk.write_bytes(b"\x89PNG\r\n\x1a\ngarbage")
    with pytest.raises(OperationFailed, match="readable image"):
        preview.render("image", junk, 100)


def test_preview_cannot_read_paths_through_the_message(tmp_path: Path) -> None:
    bad = tmp_path / "secret-name.pdf"
    bad.write_bytes(b"x")
    with pytest.raises(OperationFailed) as err:
        preview.render("pdf", bad, 100, 0)
    assert str(tmp_path) not in err.value.user_message


# --- the process runner ----------------------------------------------------------------------
def test_runaway_child_is_killed() -> None:
    with pytest.raises(OperationFailed, match="too long"):
        proc.run_limited([sys.executable, "-c", "import time; time.sleep(60)"], timeout=1)


@pytest.mark.skipif(sys.platform == "win32", reason="address-space limits need Linux/macOS")
def test_child_cannot_exceed_its_memory_limit() -> None:
    code, _out, err = proc.run_limited(
        [sys.executable, "-c", "x = bytearray(600 * 1024 * 1024); print('allocated')"],
        timeout=20,
        memory_mb=300,
    )
    assert code != 0 and "allocated" not in _out and "MemoryError" in err


# --- zip bombs --------------------------------------------------------------------------------
def test_normal_zip_and_office_files_pass(tmp_path: Path) -> None:
    import docx

    d = docx.Document()
    d.add_paragraph("Cộng hòa xã hội chủ nghĩa Việt Nam")
    d.save(tmp_path / "a.docx")
    check_zip(tmp_path / "a.docx")
    check_zip(_zip(tmp_path / "z.zip", {"a.txt": b"hello " * 1000}))
    check_zip(tmp_path / "a.docx")
    (tmp_path / "plain.txt").write_text("not a zip")
    check_zip(tmp_path / "plain.txt")  # not a zip: nothing to check


def test_highly_compressed_big_entry_is_refused(tmp_path: Path) -> None:
    bomb = _zip(tmp_path / "bomb.zip", {"zeros.bin": bytes(60 * 1024 * 1024)})
    assert bomb.stat().st_size < 200_000
    with pytest.raises(ValidationFailed, match="compressed far beyond"):
        check_zip(bomb)


def test_too_many_entries_and_too_much_data_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = get_settings()
    many = _zip(tmp_path / "many.zip", {f"{i}.txt": b"x" for i in range(10)})
    monkeypatch.setattr(s, "max_zip_entries", 5)
    with pytest.raises(ValidationFailed, match="too many entries"):
        check_zip(many)
    monkeypatch.setattr(s, "max_zip_entries", 20_000)
    monkeypatch.setattr(s, "max_unzipped_bytes", 1000)
    with pytest.raises(ValidationFailed, match="too much data"):
        check_zip(_zip(tmp_path / "big.zip", {"a": bytes(range(256)) * 10}))


# --- through the API -------------------------------------------------------------------------
def test_bomb_is_refused_at_upload_and_nothing_is_kept(client, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    bomb = _zip(tmp_path / "bomb.zip", {"zeros.bin": bytes(60 * 1024 * 1024)}).read_bytes()
    r = client.post("/api/uploads", json={"filename": "b.zip", "size": len(bomb)})
    meta = r.json()
    size = meta["chunk_size"]
    for i in range(meta["total_chunks"]):
        client.put(
            f"/api/uploads/{meta['upload_id']}/chunks/{i}", content=bomb[i * size : (i + 1) * size]
        )
    done = client.post(f"/api/uploads/{meta['upload_id']}/complete")
    assert done.status_code == 422 and "compressed" in done.text
    assert client.get(f"/api/files/{meta['upload_id']}").status_code == 404


def test_previews_work_through_the_api(client, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    f = upload(client, make_pdf(tmp_path / "a.pdf", 2, fonts=True).read_bytes(), "a.pdf")
    thumb = client.get(f"/api/files/{f['file_id']}/pages/2/thumb?w=150")
    assert thumb.status_code == 200 and thumb.content[:4] == b"\x89PNG"
    assert client.get(f"/api/files/{f['file_id']}/preview").status_code == 200


def test_api_responses_carry_a_locked_down_csp(client) -> None:  # type: ignore[no-untyped-def]
    r = client.get("/api/health")
    assert r.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_interactive_docs_are_off_outside_debug(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from apps.api.main import create_app

    monkeypatch.setattr(get_settings(), "enable_debug_plugins", False)
    with TestClient(create_app()) as c:
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert c.get(path).status_code == 404, path
