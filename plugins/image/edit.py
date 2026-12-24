"""Image editing: rotate, flip, crop, resize, adjust, compress, strip metadata, document deskew."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import ClassVar, Literal

from PIL import Image, ImageEnhance
from pydantic import BaseModel, Field, JsonValue

from core.adapters import imaging, scan
from core.config import get_settings
from core.errors import OperationFailed, ValidationFailed
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation
from plugins.image.common import COLOR, RASTER_TYPES, similarity, stem

EDIT_TYPES = RASTER_TYPES
LOSSY: list[JsonValue] = ["jpg", "webp", "avif", "heic"]  # formats with a quality setting


class _Quality(BaseModel):
    quality: int = Field(
        95, ge=1, le=100, title="Output quality", json_schema_extra={"only_for": LOSSY}
    )


class EditOp(BaseOperation):
    """Open one image, call `transform`, save it in the same format with a name suffix."""

    group: ClassVar[str] = "image"
    input_types: ClassVar[list[str]] = EDIT_TYPES
    output_types: ClassVar[list[str]] = EDIT_TYPES
    per_file: ClassVar[bool] = True
    suffix: ClassVar[str] = "edited"

    def transform(self, im: Image.Image, params: BaseModel) -> Image.Image:
        raise NotImplementedError

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        src = inputs[0]
        loaded = imaging.open_image(src)
        if loaded.frames > 1:
            raise OperationFailed(
                f"This file has {loaded.frames} frames/pages. Use “Convert image format” to split it first."
            )
        if loaded.ext not in imaging.WRITE_FORMATS:
            raise OperationFailed(f"Editing .{loaded.ext} images is not supported.")
        result = self.transform(loaded.image, params)
        if result.width * result.height > get_settings().max_image_pixels:
            raise ValidationFailed("The result would be too large.")
        out = ctx.output_dir / f"{stem(src)}_{self.suffix}.{loaded.ext}"
        quality = getattr(params, "quality", 95)
        imaging.save(result, out, loaded.ext, quality=quality, exif=loaded.exif, icc=loaded.icc,
                     background=getattr(params, "background", "#ffffff"))  # fmt: skip
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        with Image.open(outputs[0]) as im:
            return FidelityReport(details={"size": list(im.size)})


class RotateParams(_Quality):
    angle: float = Field(90, ge=-360, le=360, title="Rotate clockwise by (degrees)")
    expand: bool = Field(True, title="Grow the canvas so nothing is cut off")
    background: str = Field(
        "#ffffff", pattern=r"^#[0-9a-fA-F]{6}$", title="Fill colour", json_schema_extra=COLOR
    )


@register_operation
class Rotate(EditOp):
    id: ClassVar[str] = "image.rotate"
    title: ClassVar[str] = "Rotate image"
    title_vi: ClassVar[str] = "Xoay ảnh"
    params_schema: ClassVar[type[BaseModel]] = RotateParams
    suffix: ClassVar[str] = "rotated"

    def transform(self, im: Image.Image, params: BaseModel) -> Image.Image:
        p = RotateParams.model_validate(params)
        turns = p.angle % 360
        exact = {
            0: None,
            90: Image.Transpose.ROTATE_270,
            180: Image.Transpose.ROTATE_180,
            270: Image.Transpose.ROTATE_90,
        }
        if turns in exact:  # pixel-exact, no resampling
            op = exact[int(turns)]
            return im if op is None else im.transpose(op)
        src = imaging.visible(im)
        fill = (*_rgb(p.background), 0) if src.mode == "RGBA" else _rgb(p.background)
        return src.rotate(
            -p.angle, resample=Image.Resampling.BICUBIC, expand=p.expand, fillcolor=fill
        )


class FlipParams(_Quality):
    direction: Literal["horizontal", "vertical", "both"] = Field("horizontal", title="Flip")


@register_operation
class Flip(EditOp):
    id: ClassVar[str] = "image.flip"
    title: ClassVar[str] = "Flip image"
    title_vi: ClassVar[str] = "Lật ảnh"
    params_schema: ClassVar[type[BaseModel]] = FlipParams
    suffix: ClassVar[str] = "flipped"

    def transform(self, im: Image.Image, params: BaseModel) -> Image.Image:
        d = FlipParams.model_validate(params).direction
        if d in ("horizontal", "both"):
            im = im.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        if d in ("vertical", "both"):
            im = im.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        return im


class CropParams(_Quality):
    left_pct: float = Field(0, ge=0, lt=100, title="Cut from the left (%)")
    top_pct: float = Field(0, ge=0, lt=100, title="Cut from the top (%)")
    right_pct: float = Field(0, ge=0, lt=100, title="Cut from the right (%)")
    bottom_pct: float = Field(0, ge=0, lt=100, title="Cut from the bottom (%)")


@register_operation
class Crop(EditOp):
    id: ClassVar[str] = "image.crop"
    title: ClassVar[str] = "Crop image"
    title_vi: ClassVar[str] = "Cắt ảnh"
    params_schema: ClassVar[type[BaseModel]] = CropParams
    suffix: ClassVar[str] = "cropped"

    def transform(self, im: Image.Image, params: BaseModel) -> Image.Image:
        p = CropParams.model_validate(params)
        w, h = im.size
        box = (round(w * p.left_pct / 100), round(h * p.top_pct / 100),
               w - round(w * p.right_pct / 100), h - round(h * p.bottom_pct / 100))  # fmt: skip
        if box[2] - box[0] < 1 or box[3] - box[1] < 1:
            raise ValidationFailed("The crop removes the whole image.")
        return im.crop(box)


_IN_PIXELS: dict[str, JsonValue] = {"show_if": {"mode": ["fit", "exact"]}}


class ResizeParams(_Quality):
    mode: Literal["fit", "exact", "percent"] = Field(
        "fit", title="Mode (fit keeps the aspect ratio)"
    )
    width: int = Field(
        1280, ge=0, le=20000, title="Width in px (0 = automatic)", json_schema_extra=_IN_PIXELS
    )
    height: int = Field(
        0, ge=0, le=20000, title="Height in px (0 = automatic)", json_schema_extra=_IN_PIXELS
    )
    percent: float = Field(
        50, gt=0, le=800, title="Scale (%)", json_schema_extra={"show_if": {"mode": ["percent"]}}
    )
    only_shrink: bool = Field(True, title="Never enlarge")


@register_operation
class Resize(EditOp):
    id: ClassVar[str] = "image.resize"
    title: ClassVar[str] = "Resize image"
    title_vi: ClassVar[str] = "Đổi kích thước ảnh"
    params_schema: ClassVar[type[BaseModel]] = ResizeParams
    suffix: ClassVar[str] = "resized"

    def transform(self, im: Image.Image, params: BaseModel) -> Image.Image:
        p = ResizeParams.model_validate(params)
        w, h = im.size
        if p.mode == "percent":
            nw, nh = round(w * p.percent / 100), round(h * p.percent / 100)
        elif p.width == 0 and p.height == 0:
            raise ValidationFailed("Give a width, a height or both.")
        elif p.mode == "exact":
            nw, nh = p.width or round(w * p.height / h), p.height or round(h * p.width / w)
        else:  # fit inside the box, keep aspect ratio
            scale = min(
                p.width / w if p.width else float("inf"), p.height / h if p.height else float("inf")
            )
            nw, nh = round(w * scale), round(h * scale)
        if p.only_shrink and (nw > w or nh > h):
            return im
        nw, nh = max(nw, 1), max(nh, 1)
        if nw * nh > get_settings().max_image_pixels:
            raise ValidationFailed("The result would be too large.")
        return im.resize((nw, nh), Image.Resampling.LANCZOS)


class AdjustParams(_Quality):
    brightness: int = Field(0, ge=-100, le=100, title="Brightness (-100 to 100)")
    contrast: int = Field(0, ge=-100, le=100, title="Contrast (-100 to 100)")
    saturation: int = Field(0, ge=-100, le=100, title="Saturation (-100 to 100)")


@register_operation
class Adjust(EditOp):
    id: ClassVar[str] = "image.adjust"
    title: ClassVar[str] = "Brightness / contrast"
    title_vi: ClassVar[str] = "Độ sáng / tương phản"
    params_schema: ClassVar[type[BaseModel]] = AdjustParams
    suffix: ClassVar[str] = "adjusted"

    def transform(self, im: Image.Image, params: BaseModel) -> Image.Image:
        p = AdjustParams.model_validate(params)
        im = imaging.eight_bit(im)
        if im.mode != "L" or im.has_transparency_data:
            im = imaging.visible(im)
        alpha = im.getchannel("A") if im.mode == "RGBA" else None
        work = im.convert("RGB") if im.mode == "RGBA" else im
        if p.brightness:
            work = ImageEnhance.Brightness(work).enhance(1 + p.brightness / 100)
        if p.contrast:
            work = ImageEnhance.Contrast(work).enhance(1 + p.contrast / 100)
        if p.saturation and work.mode == "RGB":
            work = ImageEnhance.Color(work).enhance(1 + p.saturation / 100)
        if alpha is not None:
            work = work.convert("RGBA")
            work.putalpha(alpha)
        return work


class CompressParams(BaseModel):
    quality: int = Field(75, ge=1, le=100, title="Quality", json_schema_extra={"only_for": LOSSY})
    max_dimension: int = Field(0, ge=0, le=20000, title="Longest side in px (0 = keep size)")
    reduce_colors: bool = Field(
        False,
        title="PNG: reduce to 256 colours (smaller, lossy)",
        json_schema_extra={"only_for": ["png"]},
    )
    strip_metadata: bool = Field(True, title="Remove EXIF metadata")


@register_operation
class Compress(EditOp):
    id: ClassVar[str] = "image.compress"
    title: ClassVar[str] = "Compress image"
    title_vi: ClassVar[str] = "Nén ảnh"
    params_schema: ClassVar[type[BaseModel]] = CompressParams
    suffix: ClassVar[str] = "compressed"

    def transform(self, im: Image.Image, params: BaseModel) -> Image.Image:
        p = CompressParams.model_validate(params)
        if p.max_dimension and max(im.size) > p.max_dimension:
            im = im.copy()
            im.thumbnail((p.max_dimension, p.max_dimension), Image.Resampling.LANCZOS)
        return im

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = CompressParams.model_validate(params)
        src = inputs[0]
        loaded = imaging.open_image(src)
        if loaded.frames > 1:
            raise OperationFailed(
                "This file has several frames/pages; convert it to single images first."
            )
        im = self.transform(loaded.image, p)
        out = ctx.output_dir / f"{stem(src)}_{self.suffix}.{loaded.ext}"
        if p.reduce_colors and loaded.ext == "png":
            im = imaging.visible(im)
            im = (
                im.quantize(256, method=Image.Quantize.FASTOCTREE)
                if im.mode == "RGBA"
                else im.quantize(256, dither=Image.Dither.FLOYDSTEINBERG)
            )
        exif = None if p.strip_metadata else loaded.exif
        imaging.save(im, out, loaded.ext, quality=p.quality, exif=exif, icc=loaded.icc)
        if out.stat().st_size >= src.stat().st_size:
            shutil.copyfile(src, out)  # never return something bigger than the input
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        before, after = inputs[0].stat().st_size, outputs[0].stat().st_size
        warnings = (
            ["The file could not be made smaller; the original is returned."]
            if before == after
            else []
        )
        diff = similarity(inputs[0], outputs[0])
        if diff > 12:
            warnings.append(
                f"Quality loss is visible (difference {diff:.1f}/255). Raise the quality."
            )
        return FidelityReport(ok=not warnings or before == after and diff <= 12, warnings=warnings,
                              details={"size_before": before, "size_after": after, "difference": round(diff, 2)})  # fmt: skip


class StripParams(BaseModel):
    pass


@register_operation
class StripMetadata(BaseOperation):
    """Remove EXIF (including GPS), XMP, IPTC and comments. JPEGs are edited at byte level, so the
    pixels stay identical; other formats are re-saved."""

    id: ClassVar[str] = "image.strip_metadata"
    title: ClassVar[str] = "Remove EXIF / GPS"
    title_vi: ClassVar[str] = "Xoá EXIF / GPS"
    group: ClassVar[str] = "image"
    input_types: ClassVar[list[str]] = EDIT_TYPES
    output_types: ClassVar[list[str]] = EDIT_TYPES
    params_schema: ClassVar[type[BaseModel]] = StripParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        src = inputs[0]
        with Image.open(src) as probe:
            fmt = probe.format
            orientation = probe.getexif().get(imaging.ORIENTATION, 1)
        if fmt in ("JPEG", "MPO"):
            out = ctx.output_dir / f"{stem(src)}_clean.jpg"
            out.write_bytes(imaging.strip_jpeg_metadata(src.read_bytes(), int(orientation)))
            return [out]
        loaded = imaging.open_image(src)
        if loaded.frames > 1:
            raise OperationFailed(
                "This file has several frames/pages; convert it to single images first."
            )
        if loaded.ext not in imaging.WRITE_FORMATS:
            raise OperationFailed(f"Cleaning .{loaded.ext} images is not supported.")
        out = ctx.output_dir / f"{stem(src)}_clean.{loaded.ext}"
        imaging.save(loaded.image, out, loaded.ext, quality=95, exif=None, icc=loaded.icc)
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        with Image.open(outputs[0]) as im:
            exif = im.getexif()
            gps = bool(exif.get_ifd(0x8825))
            leftovers = [k for k in exif if k != imaging.ORIENTATION]
        warnings = []
        if gps or leftovers:
            warnings.append("Some metadata is still present.")
        diff = similarity(inputs[0], outputs[0])
        lossless = outputs[0].suffix in (".jpg", ".png", ".tiff", ".bmp")
        if diff > (0.6 if lossless else 6):
            warnings.append("The picture changed.")
        return FidelityReport(
            ok=not warnings, warnings=warnings, details={"difference": round(diff, 2)}
        )


class DeskewParams(BaseModel):
    mode: Literal["auto", "perspective", "rotate"] = Field(
        "auto", title="Mode (perspective = flatten a photographed page, rotate = straighten a scan)"
    )
    enhance: Literal["none", "grayscale", "bw"] = Field("none", title="Document look")
    quality: int = Field(
        95, ge=1, le=100, title="Output quality", json_schema_extra={"only_for": LOSSY}
    )


@register_operation
class Deskew(EditOp):
    id: ClassVar[str] = "image.deskew"
    title: ClassVar[str] = "Straighten document photo"
    title_vi: ClassVar[str] = "Làm thẳng ảnh chụp tài liệu"
    params_schema: ClassVar[type[BaseModel]] = DeskewParams
    suffix: ClassVar[str] = "scan"

    def transform(self, im: Image.Image, params: BaseModel) -> Image.Image:
        p = DeskewParams.model_validate(params)
        return scan.straighten(im, p.mode, p.enhance)

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        with Image.open(outputs[0]) as im:
            return FidelityReport(details={"size": list(im.size)})


def _rgb(color: str) -> tuple[int, int, int]:
    v = color.lstrip("#")
    return int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16)
