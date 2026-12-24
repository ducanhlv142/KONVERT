"""Audio and video operations: convert, extract audio, pictures and subtitles, trim, compress."""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar, Literal

from PIL import Image
from pydantic import BaseModel, Field

from core.adapters import ffmpeg
from core.config import get_settings
from core.errors import ValidationFailed
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation
from plugins.media import common

Quality = Literal["high", "medium", "low"]
BOTH = [*common.VIDEO_TYPES, *common.AUDIO_TYPES]


def _progress(ctx: JobContext, message: str) -> ffmpeg.Progress:
    return lambda fraction: ctx.progress(fraction, message)


class ConvertVideoParams(BaseModel):
    target: Literal[
        "mp4", "mkv", "webm", "mov", "avi", "wmv", "flv", "mpg", "ts", "3gp"
    ] = Field("mp4", title="Convert to")  # fmt: skip
    reencode: bool = Field(
        False,
        title="Always re-encode",
        description="Off = keep the original picture and sound untouched when the format allows it.",
    )
    quality: Quality = Field("high", title="Quality when re-encoding")


@register_operation
class ConvertVideo(BaseOperation):
    id: ClassVar[str] = "media.convert_video"
    title: ClassVar[str] = "Convert video format"
    title_vi: ClassVar[str] = "Chuyển định dạng video"
    group: ClassVar[str] = "media"
    input_types: ClassVar[list[str]] = common.VIDEO_TYPES
    output_types: ClassVar[list[str]] = common.VIDEO_TYPES
    params_schema: ClassVar[type[BaseModel]] = ConvertVideoParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = ConvertVideoParams.model_validate(params)
        info = ffmpeg.probe(inputs[0])
        args = common.video_args(info, p.target, p.quality, copy=not p.reencode)
        out = ctx.output_dir / f"{common.stem(inputs[0])}.{p.target}"
        ffmpeg.run(inputs[0], out, args, duration=info.duration,
                   progress=_progress(ctx, "Converting"))  # fmt: skip
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        src = ffmpeg.probe(inputs[0])
        return common.compare(src, ffmpeg.probe(outputs[0]), expected_duration=src.duration)


AudioTarget = Literal[
    "mp3", "m4a", "wav", "flac", "ogg", "opus", "aac", "alac", "aiff", "wma", "ac3"
]  # fmt: skip
# Codec already inside the source that can be copied into the target as it is.
_SAME_CODEC = {"mp3": "mp3", "m4a": "aac", "flac": "flac", "ogg": "vorbis", "opus": "opus",
               "aac": "aac", "alac": "alac", "wma": "wmav2", "ac3": "ac3"}  # fmt: skip


class ConvertAudioParams(BaseModel):
    target: AudioTarget = Field("mp3", title="Convert to")
    bitrate: Literal["128", "192", "256", "320"] = Field(
        "192",
        title="Bitrate (kbit/s)",
        json_schema_extra={
            "show_if": {"target": ["mp3", "m4a", "ogg", "opus", "aac", "wma", "ac3"]}
        },
    )


@register_operation
class ConvertAudio(BaseOperation):
    id: ClassVar[str] = "media.convert_audio"
    title: ClassVar[str] = "Convert audio / extract sound from video"
    title_vi: ClassVar[str] = "Chuyển định dạng âm thanh / tách tiếng từ video"
    group: ClassVar[str] = "media"
    input_types: ClassVar[list[str]] = BOTH
    output_types: ClassVar[list[str]] = common.AUDIO_TYPES
    params_schema: ClassVar[type[BaseModel]] = ConvertAudioParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = ConvertAudioParams.model_validate(params)
        info = ffmpeg.probe(inputs[0])
        source = common.need_audio(info)
        args = ["-map", "0:a:0", "-map_metadata", "0", "-vn"]
        if _SAME_CODEC.get(p.target) == source.codec:
            args += ["-c:a", "copy"]
        else:
            args += _audio_codec(p.target, p.bitrate, source)
        ext = "m4a" if p.target == "alac" else p.target  # Apple Lossless lives in .m4a files
        if p.target == "aiff":
            args += ["-write_id3v2", "1"]  # otherwise title and artist are lost
        out = ctx.output_dir / f"{common.stem(inputs[0])}.{ext}"
        ffmpeg.run(inputs[0], out, args, duration=info.duration,
                   progress=_progress(ctx, "Converting"))  # fmt: skip
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        src = ffmpeg.probe(inputs[0])
        rep = common.compare(
            src, ffmpeg.probe(outputs[0]), expected_duration=src.duration, video=False
        )
        if len(src.of("audio")) > 1:
            rep.ok = False
            rep.warnings.append("Only the first audio track was kept.")
        return rep


def _audio_codec(target: str, bitrate: str, source: ffmpeg.Stream) -> list[str]:
    if target == "wav":
        return ["-c:a", "pcm_s24le" if source.bits > 16 else "pcm_s16le"]
    if target == "aiff":
        return ["-c:a", "pcm_s24be" if source.bits > 16 else "pcm_s16be"]
    if target in ("flac", "alac"):
        return ["-c:a", target]
    encoder = {
        "mp3": "libmp3lame", "m4a": "aac", "aac": "aac", "ogg": "libvorbis", "opus": "libopus",
        "wma": "wmav2", "ac3": "ac3",
    }[target]  # fmt: skip
    args = ["-c:a", encoder, "-b:a", f"{bitrate}k"]
    if target in ("mp3", "wma"):
        args += common.stereo_48k([source])
    return args


def parse_time(text: str) -> float:
    """ "90", "1:30" or "0:01:30.5" → seconds."""
    parts = text.strip().split(":")
    try:
        if not 1 <= len(parts) <= 3:
            raise ValueError
        values = [float(x) for x in parts]
        if any(not 0 <= v < 1e7 for v in values):
            raise ValueError
    except ValueError as exc:
        raise ValidationFailed("Times look like 90, 1:30 or 0:01:30.5.") from exc
    seconds = 0.0
    for value in values:
        seconds = seconds * 60 + value
    return seconds


def _range(start: str, end: str, duration: float) -> tuple[float, float]:
    begin = parse_time(start or "0")
    stop = parse_time(end) if end.strip() else duration
    if duration and begin >= duration:
        raise ValidationFailed("The start time is after the end of the file.")
    if duration:
        stop = min(stop, duration)
    if stop <= begin:
        raise ValidationFailed("The end time must be after the start time.")
    return begin, stop


class TrimParams(BaseModel):
    start: str = Field("0", title="Start (seconds or h:mm:ss)")
    end: str = Field("", title="End (empty = to the end)")
    fast: bool = Field(
        False,
        title="Fast, without re-encoding",
        description="No quality loss, but the cut can start a few seconds early (at a key frame).",
    )


def _trim_audio_codec(source: ffmpeg.Stream, fast: bool) -> list[str]:
    """Copy where that gives an exact cut (frames are a few milliseconds long). Copied FLAC keeps
    the old length in its header, and copied Vorbis can be off by about a second."""
    if source.codec == "flac":
        return ["-c:a", "flac"]  # lossless, so re-encoding costs nothing
    if source.codec == "vorbis" and not fast:
        return ["-c:a", "libvorbis", "-q:a", "7"]
    return ["-c:a", "copy"]


# Lossless formats that cannot be written, or not cut exactly: the cut is saved as FLAC.
_CUT_AS_FLAC = {"ape", "wv", "caf", "au", "aiff", "aif", "aifc"}


@register_operation
class Trim(BaseOperation):
    id: ClassVar[str] = "media.trim"
    title: ClassVar[str] = "Cut a part of a video or audio file"
    title_vi: ClassVar[str] = "Cắt đoạn video hoặc âm thanh"
    group: ClassVar[str] = "media"
    input_types: ClassVar[list[str]] = BOTH
    output_types: ClassVar[list[str]] = BOTH
    params_schema: ClassVar[type[BaseModel]] = TrimParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = TrimParams.model_validate(params)
        src = inputs[0]
        info = ffmpeg.probe(src)
        begin, stop = _range(p.start, p.end, info.duration)
        ext = common.container_of(src)
        if info.video:
            container = ext if ext in common.COPY_VIDEO else "mp4"
            args = common.video_args(info, container, "high", copy=p.fast)
        else:
            container = "flac" if ext in _CUT_AS_FLAC else ext
            source = common.need_audio(info)
            codec = ["-c:a", "flac"] if ext in _CUT_AS_FLAC else _trim_audio_codec(source, p.fast)
            args = ["-map", "0:a:0", "-map_metadata", "0", *codec]
        out = ctx.output_dir / f"{common.stem(src)}_cut.{container}"
        ffmpeg.run(
            src, out, ["-t", f"{stop - begin:.3f}", *args],
            input_args=["-ss", f"{begin:.3f}"], duration=stop - begin,
            progress=_progress(ctx, "Cutting"),
        )  # fmt: skip
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        p = TrimParams.model_validate(params)
        src = ffmpeg.probe(inputs[0])
        begin, stop = _range(p.start, p.end, src.duration)
        return common.compare(
            src,
            ffmpeg.probe(outputs[0]),
            expected_duration=stop - begin,
            tolerance=0.25,
            video=src.video is not None,
        )


class CompressParams(BaseModel):
    level: Literal["light", "medium", "strong"] = Field("medium", title="Compression")
    max_height: Literal["original", "1080", "720", "480"] = Field(
        "original", title="Largest height (pixels)"
    )


_LEVEL_QUALITY: dict[str, Quality] = {"light": "high", "medium": "medium", "strong": "low"}


def _scaled(video: ffmpeg.Stream, max_height: str) -> tuple[int, int] | None:
    """New size when the video is taller than the limit (never enlarges)."""
    if max_height == "original" or video.height <= int(max_height):
        return None
    height = int(max_height)
    return max(2, round(video.width * height / video.height / 2) * 2), height


@register_operation
class Compress(BaseOperation):
    id: ClassVar[str] = "media.compress"
    title: ClassVar[str] = "Compress / resize video (MP4)"
    title_vi: ClassVar[str] = "Nén / đổi cỡ video (MP4)"
    group: ClassVar[str] = "media"
    input_types: ClassVar[list[str]] = common.VIDEO_TYPES
    output_types: ClassVar[list[str]] = ["video/mp4"]
    params_schema: ClassVar[type[BaseModel]] = CompressParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = CompressParams.model_validate(params)
        src = inputs[0]
        info = ffmpeg.probe(src)
        size = _scaled(common.need_video(info), p.max_height)
        video_filter = f"scale={size[0]}:{size[1]},setsar=1" if size else common.EVEN
        args = common.video_args(
            info,
            "mp4",
            _LEVEL_QUALITY[p.level],
            copy=False,
            copy_audio=True,
            video_filter=video_filter,
        )
        out = ctx.output_dir / f"{common.stem(src)}_small.mp4"
        ffmpeg.run(src, out, args, duration=info.duration,
                   progress=_progress(ctx, "Compressing"))  # fmt: skip
        if size is None and out.stat().st_size >= src.stat().st_size:
            # Never hand back a bigger file than we were given.
            out.unlink()
            out = ctx.output_dir / src.name
            out.write_bytes(src.read_bytes())
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        p = CompressParams.model_validate(params)
        src = ffmpeg.probe(inputs[0])
        rep = common.compare(
            src,
            ffmpeg.probe(outputs[0]),
            expected_duration=src.duration,
            expected_size=_scaled(common.need_video(src), p.max_height),
        )
        before, after = inputs[0].stat().st_size, outputs[0].stat().st_size
        rep.details.update(size_before=before, size_after=after)
        if outputs[0].name == inputs[0].name and before == after:
            rep.ok = False
            rep.warnings.append("Compression would not make this file smaller; it was kept as is.")
        return rep


MAX_GIF_SECONDS = 30.0


class GifParams(BaseModel):
    format: Literal["gif", "webp"] = Field(
        "gif", title="Format", description="WebP is smaller and has all colours."
    )
    start: str = Field("0", title="Start (seconds or h:mm:ss)")
    seconds: int = Field(5, ge=1, le=int(MAX_GIF_SECONDS), title="Length (seconds)")
    width: int = Field(480, ge=64, le=1280, title="Width (pixels)")
    fps: int = Field(12, ge=1, le=30, title="Frames per second")


@register_operation
class ToGif(BaseOperation):
    id: ClassVar[str] = "media.to_gif"
    title: ClassVar[str] = "Video to animated GIF / WebP"
    title_vi: ClassVar[str] = "Video thành ảnh động GIF / WebP"
    group: ClassVar[str] = "media"
    input_types: ClassVar[list[str]] = common.VIDEO_TYPES
    output_types: ClassVar[list[str]] = ["image/gif", "image/webp"]
    params_schema: ClassVar[type[BaseModel]] = GifParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = GifParams.model_validate(params)
        src = inputs[0]
        info = ffmpeg.probe(src)
        video = common.need_video(info)
        begin, stop = _range(p.start, "", info.duration)
        length = min(float(p.seconds), stop - begin) if info.duration else float(p.seconds)
        width = min(p.width, video.width)
        if p.format == "webp":
            out = ctx.output_dir / f"{common.stem(src)}.webp"
            ffmpeg.run(
                src, out,
                ["-t", f"{length:.3f}", "-map", "0:V:0", "-an",
                 "-vf", f"fps={p.fps},scale={width}:-1:flags=lanczos",
                 "-c:v", "libwebp_anim", "-q:v", "80", "-loop", "0"],
                input_args=["-ss", f"{begin:.3f}"], duration=length,
                progress=_progress(ctx, "Making WebP"),
            )  # fmt: skip
            return [out]
        # A palette built from the clip itself: far better colours than the fixed GIF palette.
        graph = (
            f"[0:V:0]fps={p.fps},scale={width}:-1:flags=lanczos,split[a][b];"
            "[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=sierra2_4a"
        )
        out = ctx.output_dir / f"{common.stem(src)}.gif"
        ffmpeg.run(
            src, out, ["-t", f"{length:.3f}", "-filter_complex", graph, "-loop", "0"],
            input_args=["-ss", f"{begin:.3f}"], duration=length,
            progress=_progress(ctx, "Making GIF"),
        )  # fmt: skip
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        with Image.open(outputs[0]) as im:  # FFmpeg cannot tell the length of a WebP
            frames, size = getattr(im, "n_frames", 1), f"{im.width}x{im.height}"
        return FidelityReport(details={"size": size, "frames": frames})


class PicturesParams(BaseModel):
    every: float = Field(
        1.0, ge=0.04, le=3600, title="One picture every … seconds",
    )  # fmt: skip
    start: str = Field("0", title="Start (seconds or h:mm:ss)")
    end: str = Field("", title="End (empty = to the end)")
    format: Literal["jpg", "png"] = Field("jpg", title="Format")


@register_operation
class ToPictures(BaseOperation):
    id: ClassVar[str] = "media.to_images"
    title: ClassVar[str] = "Take pictures from a video"
    title_vi: ClassVar[str] = "Trích ảnh từ video"
    group: ClassVar[str] = "media"
    input_types: ClassVar[list[str]] = common.VIDEO_TYPES
    output_types: ClassVar[list[str]] = ["image/jpeg", "image/png"]
    params_schema: ClassVar[type[BaseModel]] = PicturesParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = PicturesParams.model_validate(params)
        src = inputs[0]
        info = ffmpeg.probe(src)
        common.need_video(info)
        begin, stop = _range(p.start, p.end, info.duration)
        limit = get_settings().max_output_files
        if (stop - begin) / p.every > limit:
            raise ValidationFailed(
                f"That would be more than {limit} pictures. Take fewer, or a shorter part."
            )
        folder = ctx.work_dir / "pictures"
        folder.mkdir(parents=True, exist_ok=True)
        quality = ["-q:v", "2"] if p.format == "jpg" else []
        ffmpeg.run(
            src, folder / f"%05d.{p.format}",
            ["-t", f"{stop - begin:.3f}", "-map", "0:V:0", "-an",
             "-vf", f"fps=1/{p.every}:round=up:start_time=0", *quality,
             "-frames:v", str(limit)],
            input_args=["-ss", f"{begin:.3f}"], duration=stop - begin,
            progress=_progress(ctx, "Taking pictures"), many=True,
        )  # fmt: skip
        outputs = []
        for i, picture in enumerate(sorted(folder.iterdir())):
            seconds = begin + i * p.every
            stamp = f"{int(seconds // 60):02d}m{seconds % 60:05.2f}s".replace(".", "_")
            target = ctx.output_dir / f"{common.stem(src)}_{i + 1:03d}_{stamp}.{p.format}"
            outputs.append(picture.replace(target))
        return outputs

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        video = common.need_video(ffmpeg.probe(inputs[0]))
        with Image.open(outputs[0]) as im:
            ok = max(abs(im.width - video.width), abs(im.height - video.height)) <= 1
            size = f"{im.width}x{im.height}"
        return FidelityReport(
            ok=ok,
            warnings=[] if ok else ["The pictures do not have the size of the video."],
            details={"pictures": len(outputs), "size": size},
        )


class SubtitlesParams(BaseModel):
    format: Literal["srt", "vtt", "ass"] = Field("srt", title="Format")


@register_operation
class ExtractSubtitles(BaseOperation):
    id: ClassVar[str] = "media.extract_subtitles"
    title: ClassVar[str] = "Extract subtitles from a video"
    title_vi: ClassVar[str] = "Tách phụ đề từ video"
    group: ClassVar[str] = "media"
    input_types: ClassVar[list[str]] = common.VIDEO_TYPES
    output_types: ClassVar[list[str]] = ["application/x-subrip", "text/vtt", "text/x-ssa"]
    params_schema: ClassVar[type[BaseModel]] = SubtitlesParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = SubtitlesParams.model_validate(params)
        src = inputs[0]
        tracks = ffmpeg.probe(src).of("subtitle")
        text = [i for i, s in enumerate(tracks) if s.codec in common.TEXT_SUBTITLES]
        if not text:
            raise ValidationFailed(
                "The subtitles of this video are pictures, not text, and cannot be extracted."
                if tracks
                else "This video has no subtitle track."
            )
        outputs = []
        for n, index in enumerate(text, 1):
            number = f"_{n}" if len(text) > 1 else ""
            out = ctx.output_dir / f"{common.stem(src)}{number}.{p.format}"
            ffmpeg.run(src, out, ["-map", f"0:s:{index}"])
            outputs.append(out)
        return outputs

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        tracks = ffmpeg.probe(inputs[0]).of("subtitle")
        lost = len(tracks) - len(outputs)
        warnings = [f"{lost} subtitle track(s) are pictures, not text."] if lost else []
        return FidelityReport(ok=not warnings, warnings=warnings, details={"tracks": len(outputs)})
