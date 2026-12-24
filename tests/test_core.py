from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from core.detect import detect, extensions_of
from core.errors import NotFoundError
from core.registry import Registry, accepts, get_registry
from core.storage import LocalStorage, is_valid_id, new_id, sanitize_filename


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../etc/passwd", "passwd"),
        ("C:\\Users\\a\\b.pdf", "b.pdf"),
        ("Báo cáo tài chính.pdf", "Báo cáo tài chính.pdf"),
        ("a<b>:c?.txt", "a_b__c_.txt"),
        ("..hidden", "hidden"),
        ("", "file"),
        ("x" * 400 + ".pdf", "x" * 146 + ".pdf"),
    ],
)
def test_sanitize_filename(raw: str, expected: str) -> None:
    assert sanitize_filename(raw) == expected


def test_sanitize_keeps_vietnamese_nfc() -> None:
    nfd = "Tiếng Việt.docx".encode().decode()
    import unicodedata

    assert sanitize_filename(unicodedata.normalize("NFD", nfd)) == unicodedata.normalize("NFC", nfd)


def test_ids_and_traversal(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    assert is_valid_id(new_id())
    for bad in ("..", "../x", "a/b", "short"):
        with pytest.raises(NotFoundError):
            storage.file_dir(bad)


def test_purge_expired_respects_ttl_and_protection(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    old, fresh, protected = new_id(), new_id(), new_id()
    for kind, item in (("files", old), ("files", fresh), ("files", protected)):
        d = storage._dir(kind, item)
        d.mkdir()
        (d / "f.bin").write_bytes(b"x")
    past = time.time() - 7200
    for item in (old, protected):
        for p in (storage.file_dir(item), storage.file_dir(item) / "f.bin"):
            os.utime(p, (past, past))
    removed = storage.purge_expired(3600, protected=[protected])
    assert removed == [f"files/{old}"]
    assert storage.file_dir(fresh).exists() and storage.file_dir(protected).exists()


def test_detect_magic_beats_extension(tmp_path: Path) -> None:
    p = tmp_path / "scan.png"
    p.write_bytes(b"%PDF-1.7\n%...")
    d = detect(p, "scan.png")
    assert (d.extension, d.confidence, d.extension_mismatch) == ("pdf", "high", True)


def test_detect_dxf_dwg_and_fallback(tmp_path: Path) -> None:
    dxf = tmp_path / "a.bin"
    dxf.write_bytes(b"  0\nSECTION\n  2\nHEADER\n")
    assert detect(dxf).extension == "dxf"
    dwg = tmp_path / "b.dwg"
    dwg.write_bytes(b"AC1032" + b"\x00" * 100)
    assert detect(dwg).extension == "dwg"
    txt = tmp_path / "c.xyz"
    txt.write_text("xin chào", encoding="utf-8")
    assert detect(txt).confidence == "low"


def test_every_operation_tells_its_file_types() -> None:
    get_registry().scan(include_debug=False)
    for op in get_registry().describe():
        if "*/*" in op["input_types"]:
            continue
        for mime in {*op["input_types"], *op["output_types"]}:
            assert extensions_of([mime]), (op["id"], mime)
        assert op["inputs"] and op["outputs"], op["id"]
    assert extensions_of(["application/pdf", "image/jpeg"]) == ["pdf", "jpg"]


def test_registry_scan_and_duplicates() -> None:
    reg = get_registry()
    echo = reg.get("_debug.echo")
    assert echo is not None and accepts(echo, "application/pdf", "pdf")
    assert any(o["id"] == "_debug.echo" for o in reg.describe())
    with pytest.raises(ValueError, match="Duplicate"):
        _dup(echo)


def _dup(op):  # type: ignore[no-untyped-def]
    r = Registry()
    r.register(op)
    r.register(op)


def test_hints_for_the_page_name_real_options() -> None:
    """`show_if`, `only_for`, `not_from` and `needs` are plain data: a typo would hide an option."""
    from core.registry import get_registry, load_plugins

    load_plugins()
    seen = set()
    for op in get_registry().describe():
        options = op["params_schema"].get("properties", {})
        for name, prop in options.items():
            for other, values in prop.get("show_if", {}).items():
                assert set(values) <= set(options[other]["enum"]), (op["id"], name)
                assert set(values) != set(options[other]["enum"]), (op["id"], name)
                seen.add("show_if")
            for extension, choices in prop.get("not_from", {}).items():
                assert set(choices) < set(prop["enum"]), (op["id"], name, extension)
                seen.add("not_from")
            if "only_for" in prop:
                assert set(prop["only_for"]) & set(op["inputs"]), (op["id"], name)
                seen.add("only_for")
        for types in op["needs"]:
            assert set(types) <= set(op["input_types"]), op["id"]
            seen.add("needs")
    assert seen == {"show_if", "not_from", "only_for", "needs"}
