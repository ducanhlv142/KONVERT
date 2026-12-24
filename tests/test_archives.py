from __future__ import annotations

import base64
import gzip
import io
import subprocess
import tarfile
import zipfile
from pathlib import Path

import pytest

from core.adapters import bsdtar
from core.config import get_settings
from core.detect import detect
from core.errors import OperationFailed, ValidationFailed
from plugins.archive.operations import contents, safe_name
from tests.test_pdf_ops import run

needs_bsdtar = pytest.mark.skipif(not bsdtar.available(), reason="bsdtar not installed")
FILES = {
    "Tiếng Việt/Hợp đồng số 1.txt": "Đây là nội dung".encode() * 500,
    "Tiếng Việt/rỗng.bin": b"",
    "đọc tôi.md": b"# xin ch\xc3\xa0o",
}


def _zip(path: Path) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in FILES.items():
            zf.writestr(zipfile.ZipInfo(name, (2024, 5, 6, 7, 8, 10)), data)
        zf.mkdir("thư mục trống")
    return path


def _read(path: Path) -> dict[str, bytes]:
    """With the standard library, not with our own code."""
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as zf:
            assert zf.testzip() is None
            return {i.filename: zf.read(i) for i in zf.infolist() if not i.is_dir()}
    with tarfile.open(path) as tar:
        return {m.name: tar.extractfile(m).read() for m in tar if m.isfile()}  # type: ignore[union-attr]


@pytest.mark.parametrize("target", ["tar", "tar.gz", "tar.bz2", "tar.xz"])
def test_zip_to_tar_and_back(tmp_path: Path, target: str) -> None:
    src = _zip(tmp_path / "bản sao.zip")
    (out,), report = run("archive.convert", [src], {"target": target}, tmp_path / "a")
    assert out.name == f"bản sao.{target}" and report.ok and _read(out) == FILES, report
    with tarfile.open(out) as tar:
        assert "thư mục trống" in tar.getnames()
        assert abs(tar.getmember("đọc tôi.md").mtime - zipfile_time(src)) < 2
    (back,), report = run("archive.convert", [out], {"target": "zip"}, tmp_path / "b")
    assert back.name == "bản sao.zip" and report.ok and _read(back) == FILES, report


def zipfile_time(path: Path) -> float:
    import time

    with zipfile.ZipFile(path) as zf:
        return time.mktime((*zf.getinfo("đọc tôi.md").date_time, 0, 0, -1))


@needs_bsdtar
@pytest.mark.parametrize(("ext", "options"), [
    ("7z", ["--format", "7zip"]), ("iso", ["--format", "iso9660"]), ("tar.zst", ["--format", "pax", "--zstd"]),
])  # fmt: skip
def test_formats_read_by_bsdtar(tmp_path: Path, ext: str, options: list[str]) -> None:
    _zip(tmp_path / "in.zip")
    src = tmp_path / f"nén.{ext}"
    made = tmp_path / "made"
    subprocess.run(  # noqa: S603
        [str(bsdtar._exe()), "-cf", made.name, *options, "@in.zip"], cwd=tmp_path, check=True,
        env={**__import__("os").environ, "LC_ALL": "C.UTF-8"},
    )  # fmt: skip
    made.rename(src)
    assert detect(src, src.name).extension == ext.rpartition(".")[2]
    (out,), report = run("archive.convert", [src], {"target": "zip"}, tmp_path)
    assert out.name == "nén.zip" and report.ok and _read(out) == FILES, report


# From the tests of libarchive 3.8.1 (BSD-2-Clause): test_read_format_rar5_unicode.rar and
# test_read_format_cab_1.cab. Nothing we have can write these formats.
RAR5 = (
    "UmFyIRoHAQDz4YLrCwEFBwAGAQGAgIAAPP0yECgCAwuNAASNACDmxubrgAAADPCfkYvwn4yOLnR4dAoDAkaJeFby69"
    "kBSGVsbG8sIHdvcmxkISPZiwhIAgMcAAQNIAAAAACAAAAd4pK94pOQ4pOh4pOTIOKTgeKTmOKTneKTmi50eHQKAwJG"
    "iXhW8uvZARAFBAAM8J+Ri/CfjI4udHh0kNHOR2ECAxwABACgCAAAAACAAAA18J2SrvCdk47wnZOC8J2St/CdkZzwnZ"
    "OB8J2SvvCdkrgg8J2Qv/Cdkr7wnZOD8J2TgC50eHQKAwIeXHqeBOzZARAFAgAM8J+Ri/CfjI4udHh0HXdWUQMFBAA="
)
CAB = (
    "TVNDRgAAAAAKAQAAAAAAACwAAAAAAAAAAwEBAAMAAABrCQAAeAAAAAEAAAAAAAAAAAAAAAAAkT1GpSAAZW1wdHkAPA"
    "AAAAAAAAAAAJE9RqUgAGRpcjFcZmlsZTEATgAAADwAAAAAAJE9RqUgAGRpcjJcZmlsZTIAgwmNbIoAigAgICAgICAg"
    "ICAgICAgICAgICAgICAgICAgIGZpbGUgMSBjb250ZW50cwpoZWxsbwpoZWxsbwpoZWxsbwogICAgICAgICAgICAgIC"
    "AgICAgICAgICAgIGZpbGUgMiBjb250ZW50cwpoZWxsbwpoZWxsbwpoZWxsbwpoZWxsbwpoZWxsbwpoZWxsbwo="
)


@needs_bsdtar
def test_rar_and_cab(tmp_path: Path) -> None:
    rar, cab = tmp_path / "a.rar", tmp_path / "b.cab"
    rar.write_bytes(base64.b64decode(RAR5))
    cab.write_bytes(base64.b64decode(CAB))
    (out,), report = run("archive.convert", [rar], {}, tmp_path / "r")
    assert [(n, len(d)) for n, d in _read(out).items()] == [("\U0001f44b\U0001f30e.txt", 13)]
    assert report.warnings == ["2 links or special files were left out."]
    (out,), report = run("archive.convert", [cab], {}, tmp_path / "c")
    sizes = {n: len(d) for n, d in _read(out).items()}
    assert sizes == {"empty": 0, "dir1/file1": 60, "dir2/file2": 78} and report.ok


@needs_bsdtar
def test_damaged_seven_zip(tmp_path: Path) -> None:
    bad = tmp_path / "a.7z"
    bad.write_bytes(b"7z\xbc\xaf\x27\x1c" + b"\0\4" + b"junk" * 40)
    with pytest.raises(OperationFailed, match="damaged"):
        run("archive.convert", [bad], {}, tmp_path)


def test_single_compressed_file(tmp_path: Path) -> None:
    src = tmp_path / "nhật ký.txt.gz"
    src.write_bytes(gzip.compress("dòng".encode()))
    (out,), report = run("archive.convert", [src], {"target": "zip"}, tmp_path)
    assert _read(out) == {"nhật ký.txt": "dòng".encode()} and report.ok


def test_dangerous_names_and_links(tmp_path: Path) -> None:
    src = tmp_path / "a.tar"
    with tarfile.open(src, "w") as tar:
        for name in ("../../x.txt", "/etc/passwd", "a/./b.txt", "a/b.txt"):
            info = tarfile.TarInfo(name)
            info.size = 1
            tar.addfile(info, io.BytesIO(b"1"))
        link = tarfile.TarInfo("link")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/shadow"
        tar.addfile(link)
    (out,), report = run("archive.convert", [src], {}, tmp_path)
    assert sorted(_read(out)) == ["a/b (2).txt", "a/b.txt", "etc/passwd", "x.txt"]
    assert "1 links" in report.warnings[0]
    assert safe_name("C:\\Windows\\..\\a.txt") == "Windows/a.txt"


def test_limits_hold_whatever_the_archive_claims(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "bomb.gz"  # one compressed file: its size is not written anywhere
    src.write_bytes(gzip.compress(bytes(3_000_000)))
    monkeypatch.setattr(get_settings(), "max_unzipped_bytes", 1_000_000)
    with pytest.raises(ValidationFailed, match="too much data"):
        run("archive.convert", [src], {}, tmp_path / "a")
    monkeypatch.setattr(get_settings(), "max_zip_entries", 2)
    with pytest.raises(ValidationFailed, match="too many"):
        run("archive.convert", [_zip(tmp_path / "a.zip")], {"target": "tar"}, tmp_path / "b")


def test_password_protected_zip(tmp_path: Path) -> None:
    src = _zip(tmp_path / "a.zip")
    data = bytearray(src.read_bytes())
    for mark, at in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):  # set the "encrypted" flag
        pos = data.find(mark)
        while pos >= 0:
            data[pos + at] |= 1
            pos = data.find(mark, pos + 4)
    src.write_bytes(data)
    with pytest.raises(OperationFailed, match="password"):
        run("archive.convert", [src], {"target": "tar"}, tmp_path)


def test_names_stored_as_unmarked_utf8(tmp_path: Path) -> None:
    src = tmp_path / "mac.zip"
    with zipfile.ZipFile(src, "w") as zf:
        zf.writestr("x" * len("Tiếng.txt".encode()), "a")
    src.write_bytes(
        src.read_bytes().replace(b"x" * len("Tiếng.txt".encode()), "Tiếng.txt".encode())
    )
    assert list(contents(src, tmp_path / "w")[0]) == ["Tiếng.txt"]


@pytest.mark.parametrize("target", ["zip", "tar.gz"])
def test_pack(tmp_path: Path, target: str) -> None:
    for folder, text in (("a", "một"), ("b", "hai")):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "trùng tên.txt").write_text(text, encoding="utf-8")
    inputs = [tmp_path / "a" / "trùng tên.txt", tmp_path / "b" / "trùng tên.txt"]
    (out,), report = run("archive.pack", inputs, {"target": target, "name": "Hồ sơ"}, tmp_path)
    assert out.name == f"Hồ sơ.{target}" and report.ok
    assert _read(out) == {"trùng tên.txt": "một".encode(), "trùng tên (2).txt": b"hai"}
    with pytest.raises(ValidationFailed):
        run("archive.pack", inputs, {"name": "../x"}, tmp_path)
