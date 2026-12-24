"""Helpers shared by media operations: codec choices, stream mapping and output checks."""

from __future__ import annotations

from pathlib import Path

from core.adapters import ffmpeg
from core.errors import ValidationFailed
from core.registry import FidelityReport

VIDEO_TYPES = [
    "video/mp4", "video/quicktime", "video/x-matroska", "video/webm", "video/x-msvideo",
    "video/x-ms-wmv", "video/x-flv", "video/mpeg", "video/mp2t", "video/3gpp", "video/ogg",
]  # fmt: skip
AUDIO_TYPES = [
    "audio/mpeg", "audio/mp4", "audio/x-wav", "audio/flac", "audio/ogg", "audio/aac",
    "audio/x-ms-wma", "audio/x-aiff", "audio/ac3", "audio/amr", "audio/x-caf", "audio/basic",
    "audio/x-ape", "audio/x-wavpack",
]  # fmt: skip

# Video/audio codecs each container can take without re-encoding.
COPY_VIDEO = {
    "mp4": {"h264", "hevc", "mpeg4", "av1", "vp9"},
    "mov": {"h264", "hevc", "mpeg4", "prores", "mjpeg"},
    "mkv": {"h264", "hevc", "mpeg4", "av1", "vp8", "vp9", "prores", "mjpeg", "mpeg2video"},
    "webm": {"vp8", "vp9", "av1"},
    "avi": {"mpeg4", "mjpeg"},
    "wmv": {"wmv1", "wmv2", "wmv3", "vc1"},
    "flv": {"h264", "flv1"},
    "mpg": {"mpeg1video", "mpeg2video"},
    "ts": {"h264", "hevc", "mpeg2video"},
    "3gp": {"h264", "h263", "mpeg4"},
}
COPY_AUDIO = {
    "mp4": {"aac", "mp3", "ac3", "eac3", "alac"},
    "mov": {"aac", "mp3", "ac3", "alac", "pcm_s16le", "pcm_s24le"},
    "mkv": {"aac", "mp3", "ac3", "eac3", "opus", "vorbis", "flac", "alac", "dts", "pcm_s16le"},
    "webm": {"opus", "vorbis"},
    "avi": {"mp3", "ac3", "pcm_s16le"},
    "wmv": {"wmav1", "wmav2"},
    "flv": {"aac", "mp3"},
    "mpg": {"mp2", "ac3"},
    "ts": {"aac", "mp3", "mp2", "ac3", "eac3"},
    "3gp": {"aac", "amr_nb"},
}
# Other names of the same container.
SAME_CONTAINER = {
    "m4v": "mp4", "mpeg": "mpg", "vob": "mpg", "mts": "ts", "m2ts": "ts", "3g2": "3gp",
    "asf": "wmv",
}  # fmt: skip
TEXT_SUBTITLES = {"subrip", "ass", "ssa", "webvtt", "mov_text", "text"}
SUBTITLE_CODEC = {"mp4": "mov_text", "mov": "mov_text", "mkv": "srt", "webm": "webvtt"}
MKV_SUBTITLES = {"subrip", "ass", "ssa", "webvtt"}  # stored as they are, with their styles

CRF_H264 = {"high": "18", "medium": "23", "low": "28"}
CRF_VP9 = {"high": "24", "medium": "32", "low": "40"}
# Older codecs have a quantiser instead: 2 is close to the source, 31 is the worst.
QSCALE = {"high": "2", "medium": "5", "low": "9"}
OLD_VIDEO = {"avi": "mpeg4", "wmv": "wmv2", "mpg": "mpeg2video"}
OLD_AUDIO = {"avi": ("libmp3lame", "192k"), "wmv": ("wmav2", "192k"), "mpg": ("mp2", "256k")}
# 4:2:0 needs even sizes. Padding by one pixel keeps the proportions; scaling would not.
EVEN = "pad=ceil(iw/2)*2:ceil(ih/2)*2"


def stem(path: Path) -> str:
    return path.stem or "media"


def need_video(info: ffmpeg.MediaInfo) -> ffmpeg.Stream:
    if info.video is None:
        raise ValidationFailed("This file has no video.")
    return info.video


def need_audio(info: ffmpeg.MediaInfo) -> ffmpeg.Stream:
    if info.audio is None:
        raise ValidationFailed("This file has no audio.")
    return info.audio


def video_encoder(container: str, quality: str) -> list[str]:
    if container in OLD_VIDEO:
        tag = ["-vtag", "xvid"] if container == "avi" else []
        return ["-c:v", OLD_VIDEO[container], "-q:v", QSCALE[quality], *tag, "-pix_fmt", "yuv420p"]
    if container == "webm":
        return [
            "-c:v", "libvpx-vp9", "-crf", CRF_VP9[quality], "-b:v", "0", "-row-mt", "1",
            "-deadline", "good", "-cpu-used", "2", "-pix_fmt", "yuv420p",
        ]  # fmt: skip
    return [
        "-c:v",
        "libx264",
        "-crf",
        CRF_H264[quality],
        "-preset",
        "medium",
        "-pix_fmt",
        "yuv420p",
    ]


def audio_encoder(container: str, source: list[ffmpeg.Stream] | None = None) -> list[str]:
    if container == "webm":
        return ["-c:a", "libopus", "-b:a", "128k"]
    if container in OLD_AUDIO:
        codec, bitrate = OLD_AUDIO[container]
        return ["-c:a", codec, "-b:a", bitrate, *stereo_48k(source or [])]
    return ["-c:a", "aac", "-b:a", "192k"]


def stereo_48k(source: list[ffmpeg.Stream]) -> list[str]:
    """MP3, MP2 and WMA hold two channels and at most 48 kHz."""
    args = ["-ac", "2"] if any(s.channels > 2 for s in source) else []
    return args + (["-ar", "48000"] if any(s.sample_rate > 48000 for s in source) else [])


def container_of(path: Path) -> str:
    ext = path.suffix.lstrip(".").lower()
    return SAME_CONTAINER.get(ext, ext)


def video_args(
    info: ffmpeg.MediaInfo,
    container: str,
    quality: str,
    *,
    copy: bool,
    copy_audio: bool | None = None,
    video_filter: str = EVEN,
) -> list[str]:
    """Stream mapping and codecs: first video track, every audio track, text subtitles."""
    video = need_video(info)
    # FLV has room for one sound track only.
    args = ["-map", "0:V:0", "-map", "0:a:0?" if container == "flv" else "0:a?"]
    args += ["-map_metadata", "0"]
    if copy and video.codec in COPY_VIDEO[container]:
        args += ["-c:v", "copy"]
        if video.codec == "hevc" and container in ("mp4", "mov"):
            args += ["-tag:v", "hvc1"]  # otherwise Apple players refuse the file
    else:
        args += ["-vf", video_filter, *video_encoder(container, quality)]
    audio = info.of("audio")
    if audio:
        keep = copy if copy_audio is None else copy_audio
        if keep and all(s.codec in COPY_AUDIO[container] for s in audio):
            args += ["-c:a", "copy"]
        else:
            args += audio_encoder(container, audio)
    subtitles = [i for i, s in enumerate(info.of("subtitle")) if s.codec in TEXT_SUBTITLES]
    if container not in SUBTITLE_CODEC:
        subtitles = []  # `compare` reports them as lost
    for number, index in enumerate(subtitles):
        as_is = container == "mkv" and info.of("subtitle")[index].codec in MKV_SUBTITLES
        args += ["-map", f"0:s:{index}"]
        args += [f"-c:s:{number}", "copy" if as_is else SUBTITLE_CODEC[container]]
    if container in ("mp4", "mov"):
        args += ["-movflags", "+faststart"]
    if container == "avi":
        # MP3 starts 25 ms before zero. Moving everything to make up for it would put the picture
        # between two frames, which AVI cannot store: it came out one frame late.
        args += ["-avoid_negative_ts", "disabled"]
    if container == "mpg":
        args += ["-f", "vob"]  # MPEG-2 program stream; the name .mpg would give MPEG-1
    return args


def compare(
    src: ffmpeg.MediaInfo,
    out: ffmpeg.MediaInfo,
    *,
    expected_duration: float,
    tolerance: float = 0.5,
    expected_size: tuple[int, int] | None = None,
    video: bool = True,
) -> FidelityReport:
    """Duration, picture size, frame rate, tracks and sound layout of the result."""
    warnings: list[str] = []
    if expected_duration and abs(out.duration - expected_duration) > tolerance:
        warnings.append(
            f"The result lasts {out.duration:.2f} s, expected about {expected_duration:.2f} s."
        )
    if video and src.video:
        if out.video is None:
            warnings.append("The video track is missing.")
        else:
            want = expected_size or (src.video.width, src.video.height)
            got = (out.video.width, out.video.height)
            if max(abs(a - b) for a, b in zip(want, got, strict=True)) > 1:
                warnings.append(f"Picture size changed from {want} to {got}.")
            if src.video.fps and abs(out.video.fps - src.video.fps) > 0.5:
                warnings.append(
                    f"Frame rate changed from {src.video.fps:.2f} to {out.video.fps:.2f}."
                )
            lost_depth = src.video.high_bit_depth and not out.video.high_bit_depth
            if lost_depth or (src.video.hdr and out.video.pix_fmt != src.video.pix_fmt):
                warnings.append(
                    "The source is HDR or 10-bit; the result is 8-bit and colours may look flat."
                )
    if len(out.of("audio")) < (len(src.of("audio")) if video else min(len(src.of("audio")), 1)):
        warnings.append("Some audio tracks are missing.")
    if src.audio and out.audio and out.audio.channels < src.audio.channels:
        warnings.append(
            f"Sound was mixed down from {src.audio.channels} to {out.audio.channels} channels."
        )
    lost = len(src.of("subtitle")) - len(out.of("subtitle"))
    if video and lost > 0:
        warnings.append(f"{lost} subtitle track(s) could not be kept in this format.")
    details = {
        "duration": round(out.duration, 2),
        "video": f"{out.video.codec} {out.video.width}x{out.video.height}" if out.video else None,
        "audio": [s.codec for s in out.of("audio")],
    }
    return FidelityReport(ok=not warnings, warnings=warnings, details=details)
