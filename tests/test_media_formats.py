"""More video and audio containers, pictures and subtitles from a video. Needs FFmpeg."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from core.adapters import ffmpeg
from core.detect import detect
from core.errors import ValidationFailed
from tests.test_media import clip, make, pcm, ssim
from tests.test_pdf_ops import run

pytestmark = pytest.mark.skipif(not ffmpeg.available(), reason="FFmpeg not installed")

VIDEO = {"avi": "mpeg4", "wmv": "wmv2", "flv": "h264", "mpg": "mpeg2video", "ts": "h264",
         "3gp": "h264"}  # fmt: skip


@pytest.mark.parametrize("target", sorted(VIDEO))
def test_video_there_and_back(tmp_path: Path, target: str) -> None:
    src = clip(tmp_path / "phim.mp4")
    (out,), report = run("media.convert_video", [src], {"target": target}, tmp_path / "a")
    assert report.ok, report
    info = ffmpeg.probe(out)
    assert info.video and info.audio and info.video.codec == VIDEO[target]
    found = detect(out, out.name)
    assert found.extension == target and not found.extension_mismatch
    assert ssim(src, out) > 0.95
    (back,), report = run("media.convert_video", [out], {"target": "mp4"}, tmp_path / "b")
    assert report.ok and ssim(src, back) > 0.94, report


def test_streams_are_copied_where_the_container_allows(tmp_path: Path) -> None:
    src = clip(tmp_path / "a.mp4")
    for target in ("ts", "flv", "3gp"):
        (out,), _ = run("media.convert_video", [src], {"target": target}, tmp_path / target)
        assert ssim(src, out) == 1.0, target  # the very same picture data


def test_lost_tracks_are_reported(tmp_path: Path) -> None:
    subs = tmp_path / "s.srt"
    subs.write_text("1\n00:00:00,500 --> 00:00:02,000\nXin chào\n", encoding="utf-8")
    src = make(
        tmp_path / "a.mkv", "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=2",
        "-f", "lavfi", "-i", "sine=duration=2", "-f", "lavfi", "-i", "sine=f=880:duration=2",
        "-i", str(subs), "-map", "0", "-map", "1", "-map", "2", "-map", "3",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
    )  # fmt: skip
    (out,), report = run("media.convert_video", [src], {"target": "flv"}, tmp_path)
    text = " ".join(report.warnings)
    assert not report.ok and "audio tracks are missing" in text and "subtitle" in text


AUDIO = {"aac": "aac", "alac": "alac", "aiff": "pcm_s16be", "wma": "wmav2", "ac3": "ac3"}


def _tone(path: Path, rate: int = 44100, channels: int = 2, *codec: str) -> Path:
    return make(
        path, "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate={rate}:duration=3",
        "-ac", str(channels), "-metadata", "title=Bài hát", *codec,
    )  # fmt: skip


def _pitch(path: Path) -> float:
    """Loudest frequency: shows a wrong speed or sample rate at once."""
    raw = subprocess.run(  # noqa: S603
        ["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", "44100",  # noqa: S607
         "-f", "s16le", "-"], capture_output=True, check=True,
    ).stdout  # fmt: skip
    wave = np.frombuffer(raw, np.int16)[4410 : 4410 + 65536].astype(float)
    return float(np.abs(np.fft.rfft(wave * np.hanning(len(wave)))).argmax() * 44100 / 65536)


@pytest.mark.parametrize("target", sorted(AUDIO))
def test_audio_targets(tmp_path: Path, target: str) -> None:
    src = _tone(tmp_path / "a.wav")
    (out,), report = run("media.convert_audio", [src], {"target": target}, tmp_path)
    assert report.ok, report
    info = ffmpeg.probe(out)
    assert info.audio and info.audio.codec == AUDIO[target] and info.audio.channels == 2
    assert abs(_pitch(out) - 440) < 2
    assert not detect(out, out.name).extension_mismatch
    if target in ("alac", "aiff"):
        assert pcm(out) == pcm(src)
    if target in ("alac", "aiff", "wma"):
        tags = subprocess.run(  # noqa: S603
            ["ffprobe", "-v", "error", "-show_entries", "format_tags=title",  # noqa: S607
             "-of", "csv=p=0", str(out)], capture_output=True, check=True,
        ).stdout.decode("utf-8")  # fmt: skip
        assert "Bài hát" in tags


def test_high_sample_rate_and_surround_fit_into_wma(tmp_path: Path) -> None:
    src = _tone(tmp_path / "a.wav", 96000, 6)
    (out,), report = run("media.convert_audio", [src], {"target": "wma"}, tmp_path)
    assert any("mixed down" in w for w in report.warnings)
    assert abs(_pitch(out) - 440) < 2


@pytest.mark.parametrize("ext", ["aiff", "caf", "au", "wv", "wma", "ac3"])
def test_audio_sources_convert_and_cut(tmp_path: Path, ext: str) -> None:
    src = _tone(tmp_path / f"a.{ext}")
    assert detect(src, src.name).extension == ext
    (out,), report = run("media.convert_audio", [src], {"target": "flac"}, tmp_path / "f")
    assert report.ok and abs(_pitch(out) - 440) < 2, report
    if ext in ("aiff", "caf", "au", "wv"):
        assert pcm(out) == pcm(src)
    (cut,), report = run("media.trim", [src], {"start": "1", "end": "2"}, tmp_path / "t")
    assert report.ok and abs(ffmpeg.probe(cut).duration - 1) < 0.15, report


@pytest.mark.parametrize("ext", ["avi", "wmv", "flv", "mpg", "ts", "3gp"])
def test_cut_keeps_the_container(tmp_path: Path, ext: str) -> None:
    (src,), _ = run(
        "media.convert_video", [clip(tmp_path / "a.mp4")], {"target": ext}, tmp_path / "c"
    )
    (cut,), report = run("media.trim", [src], {"start": "0.5", "end": "2"}, tmp_path / "t")
    assert cut.suffix == f".{ext}" and report.ok, report


def _numbered(path: Path) -> Path:
    """Five seconds; the picture gets brighter every second, so its time can be read off it."""
    return make(
        path, "-f", "lavfi", "-i", "color=black:size=160x120:rate=25:duration=5",
        "-vf", "geq=lum='16+40*floor(T)':cb=128:cr=128", "-c:v", "libx264", "-pix_fmt", "yuv420p",
    )  # fmt: skip


def _second(picture: Path) -> int:
    with Image.open(picture) as im:
        level = im.convert("L").resize((1, 1)).getpixel((0, 0))
    return round(level * 219 / 255 / 40)


def test_pictures_are_taken_at_the_right_moments(tmp_path: Path) -> None:
    src = _numbered(tmp_path / "v.mp4")
    outs, report = run("media.to_images", [src], {"format": "png"}, tmp_path / "a")
    assert report.ok and [_second(o) for o in outs] == [0, 1, 2, 3, 4], [o.name for o in outs]
    assert outs[2].name == "v_003_00m02_00s.png"
    outs, _ = run(
        "media.to_images", [src], {"every": 2, "start": "1", "end": "4.5"}, tmp_path / "b"
    )
    assert [_second(o) for o in outs] == [1, 3] and outs[1].name == "v_002_00m03_00s.jpg"
    with pytest.raises(ValidationFailed, match="more than"):
        run("media.to_images", [clip(tmp_path / "l.mp4", "64x64", 30)], {"every": 0.04}, tmp_path)


def test_animated_webp(tmp_path: Path) -> None:
    (out,), report = run(
        "media.to_gif", [_numbered(tmp_path / "v.mp4")],
        {"format": "webp", "seconds": 3, "fps": 10, "width": 100}, tmp_path,
    )  # fmt: skip
    with Image.open(out) as im:
        assert im.format == "WEBP" and im.size == (100, 75)
        length = 0
        for i in range(im.n_frames):  # equal frames are stored once, with a longer time
            im.seek(i)
            im.load()
            length += im.info["duration"]
    assert im.n_frames >= 3 and abs(length - 3000) <= 100
    assert report.ok


def test_subtitles_come_out_with_text_and_times(tmp_path: Path) -> None:
    subs = tmp_path / "s.srt"
    subs.write_text(
        "1\n00:00:00,500 --> 00:00:01,250\nXin chào Việt Nam\n\n"
        "2\n00:00:01,500 --> 00:00:02,000\nĐường về nhà\n", encoding="utf-8",
    )  # fmt: skip
    src = make(
        tmp_path / "a.mkv", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=25:duration=3",
        "-i", str(subs), "-i", str(subs), "-map", "0", "-map", "1", "-map", "2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:s", "srt",
    )  # fmt: skip
    outs, report = run("media.extract_subtitles", [src], {}, tmp_path / "srt")
    assert [o.name for o in outs] == ["a_1.srt", "a_2.srt"] and report.ok
    text = outs[0].read_text(encoding="utf-8")
    assert re.findall(r"[\d:,]{12} --> [\d:,]{12}", text) == [
        "00:00:00,500 --> 00:00:01,250", "00:00:01,500 --> 00:00:02,000",
    ]  # fmt: skip
    assert "Xin chào Việt Nam" in text and "Đường về nhà" in text
    outs, _ = run("media.extract_subtitles", [src], {"format": "vtt"}, tmp_path / "vtt")
    assert outs[0].read_text(encoding="utf-8").startswith("WEBVTT")
    with pytest.raises(ValidationFailed, match="no subtitle"):
        run("media.extract_subtitles", [clip(tmp_path / "n.mp4")], {}, tmp_path)
