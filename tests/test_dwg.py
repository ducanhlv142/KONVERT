"""DWG input. The reference drawings are DWG/DXF pairs of the same drawing (LibreDWG's samples)."""

from __future__ import annotations

import os
import shutil
import subprocess
from collections import Counter
from pathlib import Path

import ezdxf
import pymupdf
import pytest

from core.adapters import dwg
from core.config import get_settings
from core.detect import detect
from core.errors import OperationFailed
from plugins.cad import render
from tests.test_pdf_ops import run

SAMPLES = Path(os.environ.get("KONVERT_TEST_DWG_SAMPLES", "missing"))
needs_reader = pytest.mark.skipif(
    dwg.reader() is None or not SAMPLES.is_dir(), reason="no DWG reader or sample drawings"
)
PAIRS = [
    "example_r14", "example_2000", "example_2004", "example_2007", "example_2010",
    "example_2013", "example_2018", "sample_2000", "sample_2018",
]  # fmt: skip


@pytest.mark.skipif(not os.environ.get("KONVERT_TEST_REQUIRE_ALL"), reason="only in CI")
def test_ci_really_reads_dwg() -> None:
    assert dwg.reader() and all((SAMPLES / f"{n}.dwg").is_file() for n in PAIRS)


def _shapes(path: Path) -> list[tuple[object, ...]]:
    """Type, layer and coordinates of the plain geometry and text in model space."""
    out: list[tuple[object, ...]] = []

    def r(*values: object) -> tuple[float, ...]:
        flat: list[float] = []
        for v in values:
            flat += [round(float(x), 5) + 0.0 for x in (v if hasattr(v, "__iter__") else [v])]  # type: ignore[union-attr, arg-type]
        return tuple(flat)

    for e in render.load(path).modelspace():
        kind, d = e.dxftype(), e.dxf
        if kind == "LINE":
            data: object = r(d.start, d.end)
        elif kind == "CIRCLE":
            data = r(d.center, d.radius)
        elif kind == "ARC":
            data = r(d.center, d.radius, d.start_angle, d.end_angle)
        elif kind == "ELLIPSE":
            data = r(d.center, d.major_axis, d.ratio)
        elif kind == "LWPOLYLINE":
            data = (e.closed, tuple(r(p) for p in e.get_points()))
        elif kind == "TEXT":
            data = (d.text, r(d.insert, d.height))
        elif kind == "MTEXT":
            data = (e.text, r(d.insert, d.char_height))
        elif kind == "INSERT":
            data = (d.name.lower(), r(d.insert))
        else:
            continue
        out.append((kind, d.layer, data))
    return sorted(out, key=repr)


@needs_reader
@pytest.mark.parametrize("name", PAIRS)
def test_same_drawing_as_its_dxf(tmp_path: Path, name: str) -> None:
    (out,), report = run("cad.dwg_to_dxf", [SAMPLES / f"{name}.dwg"], {}, tmp_path)
    reference = SAMPLES / f"{name}.dxf"
    got, want = Counter(_shapes(out)), Counter(_shapes(reference))
    all_kinds = reference
    if name == "example_r14":
        # Its DXF was saved with the table and a leader broken up into anonymous blocks (*T, *X);
        # the DWG still has the real objects. So their number is checked against the same drawing
        # in the 2000 format, which has them too.
        want = Counter(s for s in want.elements() if not (s[0] == "INSERT" and "('*" in repr(s)))
        all_kinds = SAMPLES / "example_2000.dxf"
    kinds = [Counter(e.dxftype() for e in render.load(p).modelspace()) for p in (out, all_kinds)]
    wrong = {
        "missing": list((want - got).elements()),
        "extra": list((got - want).elements()),
        "missing kinds": dict(kinds[1] - kinds[0]),
        "extra kinds": dict(kinds[0] - kinds[1]),
    }
    if any(wrong.values()):  # one line, so the CI summary shows all of it
        pytest.fail(f"{wrong} {report.warnings[1:]}", pytrace=False)


@needs_reader
@pytest.mark.parametrize("name", ["sample_2000", "sample_2018"])
def test_dwg_draws_like_its_dxf(tmp_path: Path, name: str) -> None:
    (a,), report = run("cad.dxf_convert", [SAMPLES / f"{name}.dwg"], {}, tmp_path / "a")
    (b,), _ = run("cad.dxf_convert", [SAMPLES / f"{name}.dxf"], {}, tmp_path / "b")
    assert report.details["dwg_reader"] == dwg.reader()
    assert any(w.startswith("The DWG was read with") for w in report.warnings)
    pix = [pymupdf.open(p)[0].get_pixmap(dpi=100).samples for p in (a, b)]
    differing = sum(x != y for x, y in zip(*pix, strict=True)) / len(pix[0])
    assert differing < 0.001, differing


@needs_reader
@pytest.mark.skipif(not shutil.which("dxf2dwg"), reason="dxf2dwg not installed")
def test_vietnamese_text_and_scale_survive(tmp_path: Path) -> None:
    doc = ezdxf.new("R2000", setup=True)
    doc.header["$INSUNITS"] = 4
    doc.styles.add("TCVN", font=".VnArial.ttf")
    msp = doc.modelspace()
    msp.add_line((0, 0), (1000, 0))
    msp.add_text("ThiÕt kÕ ®iÖn n­íc", dxfattribs={"style": "TCVN", "height": 50})
    doc.saveas(tmp_path / "a.dxf")
    subprocess.run(  # noqa: S603
        ["dxf2dwg", "-y", "-o", str(tmp_path / "a.dwg"), str(tmp_path / "a.dxf")],  # noqa: S607
        check=False, capture_output=True, timeout=60,
    )  # fmt: skip
    (out,), report = run(
        "cad.dxf_convert", [tmp_path / "a.dwg"], {"scale": "1:10", "paper": "auto"}, tmp_path / "o"
    )
    assert any(w.startswith("Converted 1 text") for w in report.warnings), report.warnings
    assert report.details["drawing_on_paper_mm"][0] == pytest.approx(100, abs=0.5)
    assert pymupdf.open(out).page_count == 1


@needs_reader
@pytest.mark.parametrize("keep", [0.5, 0.05])
def test_damaged_dwg_never_passes_silently(tmp_path: Path, keep: float) -> None:
    data = (SAMPLES / "example_2018.dwg").read_bytes()
    bad = tmp_path / "bad.dwg"
    bad.write_bytes(data[: int(len(data) * keep)])
    try:
        _, report = run("cad.dwg_to_dxf", [bad], {}, tmp_path / "o")
    except OperationFailed as exc:
        assert str(tmp_path) not in exc.user_message
    else:
        assert not report.ok


def test_dwg_is_detected(tmp_path: Path) -> None:
    f = tmp_path / "a.dwg"
    f.write_bytes(b"AC1032" + bytes(100))
    found = detect(f)
    assert (found.extension, found.mime, found.confidence) == ("dwg", "image/vnd.dwg", "high")
    assert dwg.is_dwg(f)


def test_missing_reader_is_explained(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dwg, "_oda", lambda: None)
    monkeypatch.setattr(get_settings(), "dwg2dxf_cmd", "not-installed-anywhere")
    src = tmp_path / "a.dwg"
    src.write_bytes(b"AC1032" + bytes(100))
    with pytest.raises(OperationFailed, match="not available on this server"):
        run("cad.dxf_convert", [src], {}, tmp_path / "o")


def test_reader_problems_reach_the_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The reader is replaced here, so this runs without one."""

    def fake(_exe: str, _src: Path, target: Path) -> int:
        doc = ezdxf.new("R2018")
        doc.modelspace().add_line((0, 0), (10, 10))
        doc.saveas(target)
        return problems

    monkeypatch.setattr(dwg, "_oda", lambda: "oda")
    monkeypatch.setattr(dwg, "_run_oda", fake)
    src = tmp_path / "bản vẽ.dwg"
    src.write_bytes(b"AC1032" + bytes(100))
    for problems, ok in ((0, True), (3, False)):
        for op in ("cad.dxf_convert", "cad.dwg_to_dxf"):
            (out,), report = run(op, [src], {}, tmp_path / f"{op}{problems}")
            assert out.stem == "bản vẽ" and report.ok is ok, report.warnings
            assert report.details["dwg_reader"] == dwg.ODA
            assert any("3 problem(s)" in w for w in report.warnings) is not ok
