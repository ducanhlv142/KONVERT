"""Media plugin. Engine tests need FFmpeg; they are skipped otherwise."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from core.adapters import ffmpeg
from core.detect import detect
from core.errors import OperationFailed, ValidationFailed
from core.registry import get_registry, load_plugins
from plugins.media.operations import parse_time
from tests.conftest import upload
from tests.test_api import _wait
from tests.test_pdf_ops import run

needs_ffmpeg = pytest.mark.skipif(not ffmpeg.available(), reason="FFmpeg not installed")


def make(path: Path, *args: str) -> Path:
    subprocess.run(  # noqa: S603
        ["ffmpeg", "-v", "error", "-y", *args, str(path)],  # noqa: S607
        check=True,
        capture_output=True,
    )
    return path


def clip(path: Path, size: str = "320x240", seconds: int = 3, *extra: str) -> Path:
    """Test pattern at 25 fps with a 440 Hz tone, one key frame per second."""
    codecs = {
        ".webm": ["-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "30", "-c:a", "libopus"],
    }.get(path.suffix, ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"])
    return make(
        path,
        "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=25:duration={seconds}",
        "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=44100:duration={seconds}",
        "-g", "25", *codecs, *extra,
    )  # fmt: skip


def ssim(a: Path, b: Path, filters_b: str = "null") -> float:
    """Structural similarity of the two pictures, frame by frame (1.0 = identical)."""
    done = subprocess.run(  # noqa: S603
        ["ffmpeg", "-i", str(a), "-i", str(b), "-lavfi",  # noqa: S607
         f"[0:v]setpts=PTS-STARTPTS[x];[1:v]{filters_b},setpts=PTS-STARTPTS[y];[x][y]ssim",
         "-f", "null", "-"],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    return float(re.findall(r"All:([\d.]+)", done.stderr)[-1])


def packets(path: Path, stream: str) -> str:
    """Checksum of one stream's compressed packets: equal means it was copied, not re-encoded."""
    done = subprocess.run(  # noqa: S603
        ["ffmpeg", "-v", "error", "-i", str(path), "-map", f"0:{stream}:0", "-c", "copy",  # noqa: S607
         "-bsf:v", "h264_mp4toannexb", "-f", "md5", "-"],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    return done.stdout.strip()


def pcm(path: Path) -> bytes:
    return subprocess.run(  # noqa: S603
        ["ffmpeg", "-v", "error", "-i", str(path), "-f", "s16le", "-"],  # noqa: S607
        capture_output=True, check=True,
    ).stdout  # fmt: skip


# --- without the engine ----------------------------------------------------------------------------
def test_operations_are_registered() -> None:
    load_plugins()
    ids = {op.id for op in get_registry().all()}
    assert {
        "media.convert_video", "media.convert_audio", "media.trim", "media.compress",
        "media.to_gif",
    } <= ids  # fmt: skip


@pytest.mark.parametrize(
    ("head", "mime"),
    [
        (b"\x00\x00\x00\x18ftypM4A \x00\x00", "audio/mp4"),
        (b"\x00\x00\x00\x14ftypqt  \x00\x00", "video/quicktime"),
        (b"\x00\x00\x00\x18ftypisom\x00\x00", "video/mp4"),
        (b"\x1a\x45\xdf\xa3\x9f\x42\x82\x84webm", "video/webm"),
        (b"\x1a\x45\xdf\xa3\x9f\x42\x82\x88matroska", "video/x-matroska"),
        (b"RIFF\x00\x00\x00\x00AVI LIST", "video/x-msvideo"),
        (b"\xff\xfb\x90\x00", "audio/mpeg"),
        (b"\xff\xf1\x50\x80", "audio/aac"),
    ],
)
def test_detect_media(tmp_path: Path, head: bytes, mime: str) -> None:
    path = tmp_path / "file.bin"
    path.write_bytes(head + b"\x00" * 64)
    assert detect(path).mime == mime


@pytest.mark.parametrize(
    ("name", "brand", "mime"),
    [
        ("a.m4a", b"isom", "audio/mp4"),
        ("a.mov", b"isom", "video/quicktime"),
        ("a.mp4", b"M4A ", "video/mp4"),
    ],
)
def test_detect_accepts_usual_extensions(
    tmp_path: Path, name: str, brand: bytes, mime: str
) -> None:
    path = tmp_path / name
    path.write_bytes(b"\x00\x00\x00\x18ftyp" + brand + b"\x00" * 64)
    found = detect(path, name)
    assert found.mime == mime and not found.extension_mismatch


def test_parse_time() -> None:
    assert parse_time("90") == 90 and parse_time("1:30") == 90 and parse_time("0:01:30.5") == 90.5
    for bad in ("", "abc", "-3", "1:2:3:4", "nan", "inf"):
        with pytest.raises(ValidationFailed):
            parse_time(bad)


# --- with FFmpeg -----------------------------------------------------------------------------------
@needs_ffmpeg
def test_remux_copies_streams_untouched(tmp_path: Path) -> None:
    src = clip(tmp_path / "in.mp4")
    for target in ("mkv", "mov"):
        (out,), report = run("media.convert_video", [src], {"target": target}, tmp_path / target)
        assert packets(out, "v") == packets(src, "v")
        assert report.ok, report


@needs_ffmpeg
def test_reencode_to_webm_keeps_picture(tmp_path: Path) -> None:
    src = clip(tmp_path / "in.mp4")
    (out,), report = run("media.convert_video", [src], {"target": "webm"}, tmp_path)
    info = ffmpeg.probe(out)
    assert info.video is not None and info.audio is not None
    assert (info.video.codec, info.audio.codec) == ("vp9", "opus")
    assert (info.video.width, info.video.height) == (320, 240)
    assert abs(info.duration - 3) < 0.15 and ssim(src, out) > 0.95
    assert report.ok, report


@needs_ffmpeg
def test_odd_size_is_padded_not_stretched(tmp_path: Path) -> None:
    src = make(
        tmp_path / "odd.mkv", "-f", "lavfi", "-i", "testsrc2=size=321x241:rate=25:duration=1,format=yuv444p",
        "-pix_fmt", "yuv444p", "-c:v", "ffv1",
    )  # fmt: skip
    (out,), report = run("media.convert_video", [src], {"target": "mp4"}, tmp_path)
    video = ffmpeg.probe(out).video
    assert video is not None and (video.width, video.height) == (322, 242)
    assert ssim(out, src, "pad=322:242") > 0.95
    assert report.ok, report


@needs_ffmpeg
def test_rotated_phone_video_stays_upright(tmp_path: Path) -> None:
    flat = clip(tmp_path / "flat.mp4")
    src = make(tmp_path / "phone.mp4", "-display_rotation", "90", "-i", str(flat), "-c", "copy")
    (out,), report = run("media.convert_video", [src], {"reencode": True}, tmp_path)
    video = ffmpeg.probe(out).video
    assert video is not None and (video.width, video.height) == (240, 320)
    assert ssim(out, src) > 0.95  # FFmpeg applies the rotation when it reads the source
    assert report.ok, report


@needs_ffmpeg
def test_audio_tracks_and_subtitles_survive(tmp_path: Path) -> None:
    srt = tmp_path / "s.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nXin chào Việt Nam\n", encoding="utf-8")
    base = clip(tmp_path / "base.mp4")
    src = make(
        tmp_path / "multi.mkv", "-i", str(base), "-i", str(srt), "-map", "0:v", "-map", "0:a",
        "-map", "0:a", "-map", "1:s", "-c", "copy", "-c:s", "srt",
    )  # fmt: skip
    (out,), report = run("media.convert_video", [src], {"target": "mp4"}, tmp_path)
    info = ffmpeg.probe(out)
    assert len(info.of("audio")) == 2 and len(info.of("subtitle")) == 1
    back = make(tmp_path / "back.srt", "-i", str(out), "-map", "0:s:0")
    assert "Xin chào Việt Nam" in back.read_text(encoding="utf-8")
    assert report.ok, report
    # MKV cannot hold the subtitle format of MP4 files, but keeps others with their styles.
    (mkv,), report = run("media.convert_video", [out], {"target": "mkv"}, tmp_path / "mkv")
    assert report.ok and [s.codec for s in ffmpeg.probe(mkv).of("subtitle")] == ["subrip"]
    styled = make(tmp_path / "ass.mkv", "-i", str(src), "-map", "0", "-c", "copy", "-c:s", "ass")
    (kept,), _ = run("media.compress", [styled], {}, tmp_path / "c")
    assert {s.codec for s in ffmpeg.probe(kept).of("subtitle")} <= {"ass", "mov_text"}


@needs_ffmpeg
def test_extract_audio_copy_and_lossless(tmp_path: Path) -> None:
    src = clip(tmp_path / "in.mp4")
    (m4a,), report = run("media.convert_audio", [src], {"target": "m4a"}, tmp_path / "m4a")
    assert report.ok, report
    assert ffmpeg.probe(m4a).video is None
    (wav,), report = run("media.convert_audio", [m4a], {"target": "wav"}, tmp_path / "wav")
    (flac,), report2 = run("media.convert_audio", [wav], {"target": "flac"}, tmp_path / "flac")
    assert pcm(flac) == pcm(wav)  # lossless means sample for sample
    assert report.ok and report2.ok
    for target, codec in (("mp3", "mp3"), ("ogg", "vorbis"), ("opus", "opus")):
        (out,), rep = run("media.convert_audio", [wav], {"target": target}, tmp_path / target)
        audio = ffmpeg.probe(out).audio
        assert audio is not None and audio.codec == codec
        assert rep.ok, rep


@needs_ffmpeg
def test_surround_to_mp3_warns_about_downmix(tmp_path: Path) -> None:
    src = make(
        tmp_path / "surround.wav", "-f", "lavfi", "-i", "sine=duration=1", "-ac", "6",
    )  # fmt: skip
    (out,), report = run("media.convert_audio", [src], {"target": "mp3"}, tmp_path)
    audio = ffmpeg.probe(out).audio
    assert audio is not None and audio.channels == 2
    assert not report.ok and any("mixed down" in w for w in report.warnings)


@needs_ffmpeg
def test_trim_accurate_and_fast(tmp_path: Path) -> None:
    src = clip(tmp_path / "in.mp4", seconds=6)
    params = {"start": "1.5", "end": "4"}
    (out,), report = run("media.trim", [src], params, tmp_path / "exact")
    assert abs(ffmpeg.probe(out).duration - 2.5) < 0.1
    # The first frame of the cut is the frame at 1.5 s of the source.
    assert ssim(out, src, "trim=start=1.5:end=4") > 0.95
    assert report.ok, report
    (fast,), _ = run("media.trim", [src], {**params, "fast": True}, tmp_path / "fast")
    assert 2.4 < ffmpeg.probe(fast).duration < 3.7  # starts at the key frame before 1.5 s
    for bad in ({"start": "7"}, {"start": "3", "end": "2"}):
        with pytest.raises(ValidationFailed):
            run("media.trim", [src], bad, tmp_path / "bad")


@needs_ffmpeg
def test_trim_audio(tmp_path: Path) -> None:
    src = make(tmp_path / "tone.mp3", "-f", "lavfi", "-i", "sine=duration=5")
    (out,), report = run("media.trim", [src], {"start": "1", "end": "3"}, tmp_path)
    assert out.suffix == ".mp3" and abs(ffmpeg.probe(out).duration - 2) < 0.15
    assert report.ok, report


@needs_ffmpeg
def test_compress_and_resize(tmp_path: Path) -> None:
    src = clip(tmp_path / "big.mp4", "1280x720", 2, "-crf", "4")
    (out,), report = run("media.compress", [src], {"max_height": "480"}, tmp_path / "small")
    video = ffmpeg.probe(out).video
    assert video is not None and (video.width, video.height) == (854, 480)
    assert out.stat().st_size < src.stat().st_size / 2
    assert ssim(out, src, "scale=854:480") > 0.93
    assert report.ok, report


@needs_ffmpeg
def test_compress_never_returns_a_bigger_file(tmp_path: Path) -> None:
    src = clip(tmp_path / "tiny.mp4", "320x240", 2, "-crf", "45", "-b:a", "32k")
    (out,), report = run("media.compress", [src], {"level": "light"}, tmp_path / "out")
    assert out.read_bytes() == src.read_bytes()
    assert not report.ok and any("kept as is" in w for w in report.warnings)


@needs_ffmpeg
def test_gif(tmp_path: Path) -> None:
    src = clip(tmp_path / "in.mp4")
    params = {"seconds": 2, "width": 200, "fps": 10}
    (out,), _ = run("media.to_gif", [src], params, tmp_path)
    info = ffmpeg.probe(out)
    assert info.video is not None and (info.video.width, info.video.height) == (200, 150)
    assert abs(info.duration - 2) < 0.15


@needs_ffmpeg
def test_playlist_disguised_as_video_is_refused(tmp_path: Path) -> None:
    secret = clip(tmp_path / "secret.mp4")
    trap = tmp_path / "trap.mp4"
    trap.write_text(f"ffconcat version 1.0\nfile '{secret.name}'\n", encoding="utf-8")
    hls = tmp_path / "hls.mp4"
    hls.write_text(
        "#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXTINF:10,\nhttp://127.0.0.1:9/a.ts\n#EXT-X-ENDLIST\n",
        encoding="utf-8",
    )
    for bad in (trap, hls):
        with pytest.raises(OperationFailed, match="not a supported"):
            run("media.convert_video", [bad], {}, tmp_path / bad.stem)


@needs_ffmpeg
def test_wrong_kind_of_file_is_a_clear_error(tmp_path: Path) -> None:
    silent = make(
        tmp_path / "silent.mp4", "-f", "lavfi", "-i", "testsrc2=duration=1", "-pix_fmt", "yuv420p",
    )  # fmt: skip
    with pytest.raises(ValidationFailed, match="no audio"):
        run("media.convert_audio", [silent], {}, tmp_path / "a")


@needs_ffmpeg
@pytest.mark.parametrize("ext", ["wav", "flac", "ogg", "opus", "m4a", "mp3"])
def test_trim_each_audio_format(tmp_path: Path, ext: str) -> None:
    src = make(tmp_path / f"tone.{ext}", "-f", "lavfi", "-i", "sine=duration=6")
    (out,), report = run("media.trim", [src], {"start": "2", "end": "4"}, tmp_path)
    assert out.suffix == f".{ext}"
    # Decode and count samples: a header can claim a duration the data does not have.
    seconds = len(pcm(out)) / 2 / ffmpeg.probe(out).streams[0].sample_rate
    assert abs(seconds - 2) < 0.15, seconds
    assert report.ok, report


@needs_ffmpeg
def test_ten_bit_source_warns_when_reduced_to_eight(tmp_path: Path) -> None:
    src = clip(tmp_path / "ten.mp4", "320x240", 1, "-pix_fmt", "yuv420p10le")
    (_out,), report = run("media.convert_video", [src], {"reencode": True}, tmp_path / "out")
    assert not report.ok and any("10-bit" in w for w in report.warnings)


@needs_ffmpeg
def test_video_through_the_api(client, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    data = clip(tmp_path / "phim.mp4", seconds=1).read_bytes()
    f = upload(client, data, "phim.mp4")
    assert f["mime"] == "video/mp4" and not f["extension_mismatch"]
    body = {"operation_id": "media.convert_audio", "file_ids": [f["file_id"]], "params": {}}
    r = client.post("/api/jobs", json=body)
    assert r.status_code == 201, r.text
    job = _wait(client, r.json()["id"], timeout=30)
    assert job["status"] == "succeeded", job
    assert job["outputs"] == ["phim.mp3"] and job["fidelity"]["ok"]
    assert client.get(f"/api/jobs/{job['id']}/download").content[:3] == b"ID3"
