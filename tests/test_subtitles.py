from __future__ import annotations

from pathlib import Path

import pytest

from core.detect import detect
from core.errors import OperationFailed, ValidationFailed
from plugins.subtitle import formats
from tests.test_pdf_ops import run

SRT = """1
00:00:01,000 --> 00:00:03,500
Xin chào <i>Việt Nam</i>!
- Dòng thứ hai & <b>đậm</b>

2
00:01:00,040 --> 00:01:02,000
Đường về nhà

3
01:02:03,004 --> 01:02:05,678
5 < 6 {thật đấy}
"""


def _file(tmp: Path, name: str, text: str, encoding: str = "utf-8") -> Path:
    path = tmp / name
    path.write_bytes(text.encode(encoding))
    return path


def _cues(path: Path) -> list[tuple[int, int, str]]:
    kind = path.suffix[1:]
    found = formats.READERS[kind](path.read_text(encoding="utf-8")).cues
    return [(c.start, c.end, c.text) for c in found]


def test_there_and_back_through_every_format(tmp_path: Path) -> None:
    src = _file(tmp_path, "phim.srt", SRT)
    assert detect(src, src.name).mime == "application/x-subrip"
    (vtt,), report = run("subtitle.convert", [src], {"target": "vtt"}, tmp_path / "v")
    assert report.ok and report.details["subtitles"] == 3, report
    text = vtt.read_text(encoding="utf-8")
    assert text.startswith("WEBVTT\n\n") and "00:00:01.000 --> 00:00:03.500" in text
    assert "&amp; <b>đậm</b>" in text and "5 &lt; 6" in text
    (back,), report = run("subtitle.convert", [vtt], {"target": "srt"}, tmp_path / "s")
    assert report.ok and _cues(back) == _cues(src)
    (ass,), report = run("subtitle.convert", [src], {"target": "ass"}, tmp_path / "a")
    assert report.ok and r"Xin chào {\i1}Việt Nam{\i0}!\N- Dòng" in ass.read_text(encoding="utf-8")
    (back,), report = run("subtitle.convert", [ass], {"target": "srt"}, tmp_path / "b")
    assert report.ok, report
    for (s1, e1, t1), (s2, e2, t2) in zip(_cues(src), _cues(back), strict=True):
        assert abs(s1 - s2) <= 5 and abs(e1 - e2) <= 5
        assert t1.replace("{", "(").replace("}", ")") == t2
    (txt,), report = run("subtitle.convert", [src], {"target": "txt"}, tmp_path / "t")
    assert report.ok and txt.read_text(encoding="utf-8").splitlines() == [
        "Xin chào Việt Nam! - Dòng thứ hai & đậm", "Đường về nhà", "5 < 6 {thật đấy}",
    ]  # fmt: skip


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "cp1258"])
def test_old_encodings_become_clean_utf8(tmp_path: Path, encoding: str) -> None:
    text = "1\r\n00:00:01,000 --> 00:00:02,000\r\nTiếng Việt có dấu\r\n"
    if encoding == "cp1258":  # accents are separate characters there
        import unicodedata

        text = "".join(
            unicodedata.normalize("NFD", c) if c in "ếệấ" else c for c in text
        ).replace("e\u0302\u0301", "ê\u0301").replace("e\u0323\u0302", "ê\u0323").replace(
            "a\u0302\u0301", "â\u0301"
        )  # fmt: skip
    src = _file(tmp_path, "a.srt", text, encoding)
    (out,), report = run("subtitle.convert", [src], {}, tmp_path)
    assert report.ok and "Tiếng Việt có dấu" in out.read_text(encoding="utf-8")


def test_moving_and_stretching(tmp_path: Path) -> None:
    src = _file(tmp_path, "a.srt", SRT)
    (out,), report = run("subtitle.convert", [src], {"shift": -2.5}, tmp_path / "a")
    assert report.ok and _cues(out)[0][:2] == (0, 1000) and _cues(out)[1][:2] == (57540, 59500)
    (out,), report = run("subtitle.convert", [src], {"shift": -30}, tmp_path / "b")
    assert len(_cues(out)) == 2 and "1 subtitles" in report.warnings[0]
    (out,), _ = run("subtitle.convert", [src], {"frame_rate": "25 to 23.976"}, tmp_path / "c")
    assert abs(_cues(out)[2][0] - 3723004 * 25 * 1001 / 24000) <= 1
    with pytest.raises(ValidationFailed, match="no subtitle is left"):
        run("subtitle.convert", [src], {"shift": -9000}, tmp_path / "d")


ASS = """[Script Info]
ScriptType: v4.00+
[V4+ Styles]
Format: Name, Fontname
Style: Chính,Arial
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Comment: 0,0:00:00.00,0:00:09.00,Chính,,0,0,0,,ghi chú
Dialogue: 0,0:00:05.00,0:00:06.00,Chính,,0,0,0,,{\\an8\\c&H00FF&}Trên, có dấu phẩy
Dialogue: 0,0:00:01.50,0:00:02.25,Chính,,0,0,0,,{\\b1}Đầu{\\b0} tiên\\Nhai dòng
Dialogue: 0,0:00:01.00,0:00:09.00,Chính,,0,0,0,,{\\p1}m 0 0 l 100 0
"""


def test_ass_styles(tmp_path: Path) -> None:
    src = _file(tmp_path, "a.ass", ASS)
    (out,), report = run("subtitle.convert", [src], {"target": "srt"}, tmp_path / "a")
    assert _cues(out) == [
        (1500, 2250, "<b>Đầu</b> tiên\nhai dòng"), (5000, 6000, "Trên, có dấu phẩy"),
    ]  # fmt: skip
    assert "Colours, positions" in report.warnings[0]
    (out,), report = run("subtitle.convert", [src], {"target": "ass", "shift": 1}, tmp_path / "b")
    text = out.read_text(encoding="utf-8")
    assert report.ok, report
    assert "Style: Chính,Arial" in text and r"0:00:06.00,0:00:07.00,Chính,,0,0,0,,{\an8" in text


def test_vtt_extras_are_dropped_and_reported(tmp_path: Path) -> None:
    src = _file(
        tmp_path, "a.vtt",
        "WEBVTT\n\nNOTE bỏ qua --> dòng này\n\nSTYLE\n::cue { color: red }\n\n"
        "intro\n00:01.000 --> 00:02.000 align:start\n<v An>Chào <c.red>bạn</c> &amp; tôi</v>\n",
    )  # fmt: skip
    (out,), report = run("subtitle.convert", [src], {"target": "srt"}, tmp_path)
    assert _cues(out) == [(1000, 2000, "Chào bạn & tôi")] and "Colours" in report.warnings[0]


def test_not_a_subtitle_file(tmp_path: Path) -> None:
    with pytest.raises(ValidationFailed, match="No subtitles"):
        run("subtitle.convert", [_file(tmp_path, "a.srt", "chỉ là chữ")], {}, tmp_path)
    (tmp_path / "b.srt").write_bytes(b"\x00\x01\x02" * 50)
    with pytest.raises(OperationFailed):
        run("subtitle.convert", [tmp_path / "b.srt"], {}, tmp_path)
