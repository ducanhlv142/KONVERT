"""FFmpeg / ffprobe through their command lines. Replaceable behind this interface.

Safety: uploaded media can be a disguised playlist that makes FFmpeg fetch URLs or read other local
files, so every input is opened with a protocol whitelist (local files only) and a demuxer whitelist
(real containers only: no HLS, concat or DASH). Each call has a time limit and the process is killed
if the job is stopped.
"""

from __future__ import annotations

import contextlib
import json
import shutil
import subprocess
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.config import get_settings
from core.errors import OperationFailed

_DEMUXERS = (
    "mov,matroska,webm,avi,mp3,wav,flac,ogg,aac,gif,asf,flv,mpeg,mpegts,aiff,ac3,amr,caf,au,ape,wv"
)
# Input options: must come before every `-i`.
_SAFE_INPUT = ["-protocol_whitelist", "file", "-format_whitelist", _DEMUXERS]

Progress = Callable[[float], None]


@dataclass(frozen=True)
class Stream:
    kind: str  # video | audio | subtitle | cover | other
    codec: str
    width: int = 0  # as displayed (rotation applied)
    height: int = 0
    fps: float = 0.0
    pix_fmt: str = ""
    transfer: str = ""
    channels: int = 0
    sample_rate: int = 0
    bits: int = 0  # bits per sample of lossless/PCM audio

    @property
    def hdr(self) -> bool:
        return self.transfer in ("smpte2084", "arib-std-b67")

    @property
    def high_bit_depth(self) -> bool:
        return any(tag in self.pix_fmt for tag in ("p10", "p12", "p16"))


@dataclass(frozen=True)
class MediaInfo:
    duration: float  # seconds, 0 if unknown
    streams: list[Stream] = field(default_factory=list)

    def of(self, kind: str) -> list[Stream]:
        return [s for s in self.streams if s.kind == kind]

    @property
    def video(self) -> Stream | None:
        found = self.of("video")
        return found[0] if found else None

    @property
    def audio(self) -> Stream | None:
        found = self.of("audio")
        return found[0] if found else None


def _exe(configured: str) -> str:
    found = shutil.which(configured)
    if found is None:
        raise OperationFailed("Media conversion is not available on this server (FFmpeg missing).")
    return found


def available() -> bool:
    settings = get_settings()
    return bool(shutil.which(settings.ffmpeg_cmd) and shutil.which(settings.ffprobe_cmd))


def probe(path: Path) -> MediaInfo:
    cmd = [
        _exe(get_settings().ffprobe_cmd), "-v", "error", *_SAFE_INPUT,
        "-print_format", "json", "-show_format", "-show_streams", str(path),
    ]  # fmt: skip
    try:
        done = subprocess.run(cmd, capture_output=True, timeout=60, check=False)  # noqa: S603
    except subprocess.TimeoutExpired as exc:
        raise OperationFailed("Reading the media file took too long.") from exc
    if done.returncode != 0:
        raise OperationFailed("This file is not a supported audio or video file, or it is damaged.")
    data = json.loads(done.stdout.decode("utf-8", "replace") or "{}")
    streams = [_stream(s) for s in data.get("streams", [])]
    return MediaInfo(duration=_float(data.get("format", {}).get("duration")), streams=streams)


def _float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _rate(value: str) -> float:
    num, _, den = value.partition("/")
    return _float(num) / _float(den) if _float(den) else _float(num)


def _stream(raw: dict[str, Any]) -> Stream:
    kind = raw.get("codec_type", "other")
    if kind == "video" and raw.get("disposition", {}).get("attached_pic"):
        kind = "cover"
    width, height = int(raw.get("width") or 0), int(raw.get("height") or 0)
    rotation = next(
        (side["rotation"] for side in raw.get("side_data_list", []) if "rotation" in side), 0
    )
    if int(_float(rotation)) % 180:
        width, height = height, width
    return Stream(
        kind=kind,
        codec=raw.get("codec_name", ""),
        width=width,
        height=height,
        fps=_rate(raw.get("avg_frame_rate") or "0"),
        pix_fmt=raw.get("pix_fmt", ""),
        transfer=raw.get("color_transfer", ""),
        channels=int(raw.get("channels") or 0),
        sample_rate=int(raw.get("sample_rate") or 0),
        bits=int(raw.get("bits_per_raw_sample") or raw.get("bits_per_sample") or 0),
    )


def run(
    src: Path,
    out: Path,
    output_args: list[str],
    *,
    input_args: list[str] | None = None,
    duration: float = 0.0,
    progress: Progress = lambda _f: None,
    many: bool = False,
) -> None:
    """ffmpeg [input_args] -i src [output_args] out, reporting progress against `duration`.

    `many`: `out` is a pattern such as `%05d.png` in a folder that is empty before the call."""
    cmd = [
        _exe(get_settings().ffmpeg_cmd), "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-progress", "pipe:1", "-nostats", *_SAFE_INPUT, *(input_args or []), "-i", str(src),
        *output_args, str(out),
    ]  # fmt: skip
    with tempfile.TemporaryFile() as errors:  # a pipe could fill up and block FFmpeg
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=errors)  # noqa: S603
        timed_out = threading.Event()

        def stop() -> None:
            timed_out.set()
            proc.kill()

        timer = threading.Timer(get_settings().job_time_limit, stop)
        timer.start()
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                key, _, value = line.decode("ascii", "ignore").strip().partition("=")
                if key == "out_time_us" and duration > 0:
                    progress(min(_float(value) / 1e6 / duration, 0.99))
            proc.wait()
        finally:
            timer.cancel()
            if proc.poll() is None:  # the job was stopped (time limit, cancel) while reading
                with contextlib.suppress(OSError):
                    proc.kill()
                proc.wait()
    if timed_out.is_set():
        raise OperationFailed("Processing took too long and was stopped.")
    made = any(out.parent.iterdir()) if many else out.is_file() and out.stat().st_size > 0
    if proc.returncode != 0 or not made:
        raise OperationFailed("FFmpeg could not process this file with these settings.")
