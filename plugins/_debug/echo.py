"""Debug operation used to exercise the job pipeline end to end. Disabled unless
KONVERT_ENABLE_DEBUG_PLUGINS=true."""

from __future__ import annotations

import shutil
import time
from pathlib import Path
from typing import ClassVar

from pydantic import BaseModel, Field

from core.errors import OperationFailed
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation


class EchoParams(BaseModel):
    steps: int = Field(5, ge=1, le=100, title="Progress steps")
    delay_ms: int = Field(200, ge=0, le=10_000, title="Delay per step (ms)")
    fail: bool = Field(False, title="Simulate a failure")


@register_operation
class Echo(BaseOperation):
    id: ClassVar[str] = "_debug.echo"
    title: ClassVar[str] = "Echo (debug)"
    group: ClassVar[str] = "debug"
    max_inputs: ClassVar[int | None] = None
    input_types: ClassVar[list[str]] = ["*/*"]
    output_types: ClassVar[list[str]] = ["*/*"]
    params_schema: ClassVar[type[BaseModel]] = EchoParams

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = EchoParams.model_validate(params)
        outputs: list[Path] = []
        for i in range(p.steps):
            time.sleep(p.delay_ms / 1000)
            ctx.progress((i + 1) / p.steps, f"Step {i + 1}/{p.steps}")
            if p.fail and i == p.steps // 2:
                raise OperationFailed("Simulated failure.")
        for src in inputs:
            dst = ctx.output_dir / f"echo_{src.name}"
            shutil.copyfile(src, dst)
            outputs.append(dst)
        return outputs

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        same = all(a.read_bytes() == b.read_bytes() for a, b in zip(inputs, outputs, strict=True))
        return FidelityReport(ok=same, warnings=[] if same else ["Output differs from input."])
