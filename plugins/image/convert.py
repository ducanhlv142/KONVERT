"""Image format conversion: common, web, icon, print and game formats, and SVG → raster."""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar, Literal

from PIL import Image
from pydantic import BaseModel, Field

from core.adapters import imaging, mupdf
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation
from plugins.image.common import COLOR, RASTER_TYPES, READ_ONLY_TYPES, similarity, stem

LOSSLESS_TARGETS = {"png", "tiff", "bmp", "jp2", "tga", "ppm", "qoi"}
LOSSY_SOURCES = ("jpg", "webp", "avif", "heic")
ICONS = {"ico": 256, "icns": 1024}  # largest picture an icon file holds
ANIMATED = ("gif", "webp", "png", "avif")  # can move, both as source and as target


class ConvertParams(BaseModel):
    target: Literal[
        "png", "jpg", "webp", "avif", "tiff", "bmp", "gif", "heic",
        "ico", "icns", "jp2", "tga", "ppm", "qoi",
    ] = Field("png", title="Convert to")  # fmt: skip
    animation: Literal["keep", "frames"] = Field(
        "keep",
        title="Moving pictures",
        description="keep = stay moving where the format can (GIF, WebP, PNG, AVIF); "
        "frames = one file per frame.",
        json_schema_extra={"only_for": ["gif", "webp", "png", "avif", "tiff"]},
    )
    quality: int = Field(
        90,
        ge=1,
        le=100,
        title="Quality",
        json_schema_extra={"show_if": {"target": ["jpg", "webp", "avif", "heic"]}},
    )
    keep_metadata: bool = Field(True, title="Keep EXIF metadata")
    background: str = Field(
        "#ffffff",
        pattern=r"^#[0-9a-fA-F]{6}$",
        title="Background for transparency",
        json_schema_extra=COLOR,
    )
    svg_dpi: int = Field(96, ge=36, le=600, title="SVG resolution (DPI)",
                         json_schema_extra={"only_for": ["svg"]})  # fmt: skip


_TIFF_MODES = {"1", "L", "LA", "RGB", "RGBA", "CMYK", "I;16", "I", "F"}  # kept as they are


@register_operation
class Convert(BaseOperation):
    id: ClassVar[str] = "image.convert"
    title: ClassVar[str] = "Convert image format"
    title_vi: ClassVar[str] = "Chuyển định dạng ảnh"
    group: ClassVar[str] = "image"
    input_types: ClassVar[list[str]] = [*RASTER_TYPES, *READ_ONLY_TYPES, "image/svg+xml"]
    output_types: ClassVar[list[str]] = [*RASTER_TYPES, *READ_ONLY_TYPES[:6]]
    params_schema: ClassVar[type[BaseModel]] = ConvertParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = ConvertParams.model_validate(params)
        src = inputs[0]
        base = stem(src)
        if _is_svg(src):
            ctx.progress(0.2, "Rendering SVG")
            png = work = ctx.work_dir / "svg.png"
            work.write_bytes(mupdf.render_svg_png(src, p.svg_dpi))
            return [self._write(png, ctx.output_dir / f"{base}.{p.target}", p, keep_meta=False)]

        loaded = imaging.open_image(src)
        if loaded.frames > 1:
            return self._multi_frame(src, loaded.ext, base, p, ctx)
        out = ctx.output_dir / f"{base}.{p.target}"
        imaging.save(
            loaded.image, out, p.target, quality=p.quality, background=p.background,
            exif=loaded.exif if p.keep_metadata else None, icc=loaded.icc,
        )  # fmt: skip
        return [out]

    def _write(self, src: Path, out: Path, p: ConvertParams, keep_meta: bool) -> Path:
        loaded = imaging.open_image(src)
        imaging.save(loaded.image, out, p.target, quality=p.quality, background=p.background,
                     exif=loaded.exif if keep_meta else None, icc=loaded.icc)  # fmt: skip
        return out

    def _multi_frame(
        self, src: Path, ext: str, base: str, p: ConvertParams, ctx: JobContext
    ) -> list[Path]:
        frames = imaging.iter_frames(src)
        if p.animation == "keep" and ext in ANIMATED and p.target in ANIMATED:
            out = ctx.output_dir / f"{base}.{p.target}"
            imaging.save_animation(frames, out, p.target, p.quality)
            return [out]
        if p.target in ("tiff", "gif"):  # these can hold several frames in one file
            out = ctx.output_dir / f"{base}.{p.target}"
            if p.target == "gif":
                imaging.save_animation(frames, out, "gif", p.quality)
            else:
                first, *more = [f if f.mode in _TIFF_MODES else imaging.visible(f) for f in frames]
                first.save(out, "TIFF", save_all=True, append_images=more, compression="tiff_lzw")
            return [out]
        outs: list[Path] = []
        for i, frame in enumerate(frames):
            out = ctx.output_dir / f"{base}_p{i + 1:03d}.{p.target}"
            imaging.save(frame, out, p.target, quality=p.quality, background=p.background)
            outs.append(out)
            ctx.progress((i + 1) / len(frames), f"Frame {i + 1}/{len(frames)}")
        return outs

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        p = ConvertParams.model_validate(params)
        src = inputs[0]
        if _is_svg(src):
            return FidelityReport(details={"size": Image.open(outputs[0]).size})
        loaded = imaging.open_image(src)
        warnings: list[str] = []
        icon = p.target in ICONS
        if not icon:
            with Image.open(outputs[0]) as first:
                if first.size != loaded.image.size:
                    warnings.append(f"Size changed from {loaded.image.size} to {first.size}.")
        elif max(loaded.image.size) > ICONS[p.target]:
            warnings.append(
                f"An .{p.target} icon holds at most {ICONS[p.target]} pixels; "
                f"the picture was reduced from {max(loaded.image.size)}."
            )
        if loaded.ext == "psd":
            warnings.append("Layers were merged: a PSD is read as the picture Photoshop saved.")
        tolerance = (
            0.6 if p.target in LOSSLESS_TARGETS and loaded.ext not in LOSSY_SOURCES else 10.0
        )
        diff = similarity(src, outputs[0], p.background, squared=icon)
        if diff > tolerance:
            warnings.append(
                f"The picture differs noticeably from the original (difference {diff:.1f}/255)."
            )
        return FidelityReport(
            ok=not warnings, warnings=warnings, details={"difference": round(diff, 2)}
        )


def _is_svg(path: Path) -> bool:
    from core.detect import detect

    return detect(path, path.name).extension == "svg"
