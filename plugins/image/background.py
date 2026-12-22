"""Remove the background of a picture with a local AI model (U²-Net). Nothing leaves the server."""

from __future__ import annotations

from pathlib import Path
from threading import Lock
from typing import ClassVar, Literal

import numpy as np
from PIL import Image
from pydantic import BaseModel, Field

from core.adapters import imaging, matting
from core.config import get_settings
from core.errors import OperationFailed
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation
from plugins.image.common import COLOR, RASTER_TYPES, stem

# Share of the picture the model kept: outside this range the result is probably not useful.
MIN_KEPT = 0.01
MAX_KEPT = 0.97

# share of the picture kept as subject, by output file (the check runs right after `run`)
_kept: dict[str, float] = {}
_kept_lock = Lock()


class RemoveBackgroundParams(BaseModel):
    model: Literal["fast", "quality"] = Field(
        "quality", title="Model (quality is 176 MB and slower, fast is 5 MB)"
    )
    fill: Literal["transparent", "colour"] = Field("transparent", title="Behind the subject")
    background: str = Field(
        "#ffffff", pattern=r"^#[0-9a-fA-F]{6}$", title="Colour (if not transparent)",
        json_schema_extra=COLOR,
    )  # fmt: skip


@register_operation
class RemoveBackground(BaseOperation):
    id: ClassVar[str] = "image.remove_background"
    title: ClassVar[str] = "Remove image background (AI)"
    title_vi: ClassVar[str] = "Xoá nền ảnh (AI)"
    group: ClassVar[str] = "image"
    input_types: ClassVar[list[str]] = RASTER_TYPES
    output_types: ClassVar[list[str]] = ["image/png", "image/jpeg", "image/webp"]
    per_file: ClassVar[bool] = True
    params_schema: ClassVar[type[BaseModel]] = RemoveBackgroundParams

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = RemoveBackgroundParams.model_validate(params)
        src = inputs[0]
        loaded = imaging.open_image(src)
        if loaded.frames > 1:
            raise OperationFailed(
                f"This file has {loaded.frames} frames/pages. Use “Convert image format” to split it first."
            )
        if loaded.image.width * loaded.image.height > get_settings().max_image_pixels:
            raise OperationFailed("The picture is too large.")
        rgb = imaging.flatten(loaded.image, "#ffffff")
        mask = matting.alpha(rgb, p.model)
        share = float((mask > 0.5).mean())
        if p.fill == "transparent":
            out = ctx.output_dir / f"{stem(src)}_nobg.png"
            result = rgb.convert("RGBA")
            result.putalpha(Image.fromarray(np.rint(mask * 255).astype(np.uint8), "L"))
            imaging.save(result, out, "png", icc=loaded.icc)
        else:
            ext = loaded.ext if loaded.ext in ("png", "jpg", "jpeg", "webp") else "png"
            out = ctx.output_dir / f"{stem(src)}_nobg.{ext}"
            fill = Image.new("RGB", rgb.size, p.background)
            result = Image.composite(
                rgb, fill, Image.fromarray(np.rint(mask * 255).astype(np.uint8), "L")
            )
            imaging.save(result, out, ext, icc=loaded.icc)
        with _kept_lock:
            _kept[str(out)] = share
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        p = RemoveBackgroundParams.model_validate(params)
        warnings: list[str] = []
        original = imaging.open_image(inputs[0]).image
        with Image.open(outputs[0]) as im:
            size_ok = im.size == original.size
        with _kept_lock:
            kept = _kept.pop(str(outputs[0]), 1.0)
        if not size_ok:
            warnings.append("The result has a different size from the original.")
        if kept < MIN_KEPT:
            warnings.append("Almost nothing was kept as the subject. Try the other model.")
        elif kept > MAX_KEPT:
            warnings.append(
                "Almost the whole picture was kept: the subject may not have been separated."
            )
        return FidelityReport(
            ok=not warnings,
            warnings=warnings,
            details={"kept_share": round(kept, 3), "model": p.model},
        )
