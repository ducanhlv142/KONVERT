"""Run operations. Phase 0 runs a single step; multi-step chains and the converter graph come later."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import ValidationError

from core.errors import NotFoundError, OperationFailed, ValidationFailed
from core.registry import FidelityReport, JobContext, Operation, Registry


def parse_params(op: Operation, raw: dict[str, Any]) -> Any:
    """Validate raw params against the operation's schema."""
    try:
        return op.params_schema.model_validate(raw)
    except ValidationError as exc:
        fields = ", ".join(".".join(str(p) for p in e["loc"]) or "params" for e in exc.errors())
        raise ValidationFailed(f"Invalid parameters: {fields}.") from exc


def run_operation(
    registry: Registry,
    op_id: str,
    inputs: list[Path],
    raw_params: dict[str, Any],
    ctx: JobContext,
) -> tuple[list[Path], FidelityReport]:
    """Run one operation and return (output files, fidelity report)."""
    op = registry.get(op_id)
    if op is None:
        raise NotFoundError(f"Unknown operation: {op_id}")
    params = parse_params(op, raw_params)
    ctx.output_dir.mkdir(parents=True, exist_ok=True)
    ctx.work_dir.mkdir(parents=True, exist_ok=True)
    outputs = op.run(inputs, params, ctx)
    missing = [p for p in outputs if not p.is_file()]
    if not outputs or missing:
        raise OperationFailed("The operation did not produce any output.")
    return outputs, op.validate_output(inputs, outputs, params)
