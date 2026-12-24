"""Run operations. Phase 0 runs a single step; multi-step chains and the converter graph come later."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import ValidationError

from core.errors import KonvertError, NotFoundError, OperationFailed, ValidationFailed
from core.registry import FidelityReport, JobContext, Operation, Registry


def parse_params(op: Operation, raw: dict[str, Any]) -> Any:
    """Validate raw params against the operation's schema."""
    try:
        return op.params_schema.model_validate(raw)
    except ValidationError as exc:
        names: list[str] = []
        for error in exc.errors():
            name = str(error["loc"][0]) if error["loc"] else "params"
            field = op.params_schema.model_fields.get(name)
            names.append(field.title if field and field.title else name)
        raise ValidationFailed(f"Please check: {'; '.join(dict.fromkeys(names))}.") from exc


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
    if op.per_file:
        return _run_each(op, params, inputs, ctx)
    outputs = op.run(inputs, params, ctx)
    _require_outputs(outputs)
    return outputs, op.validate_output(inputs, outputs, params)


def _require_outputs(outputs: list[Path]) -> None:
    if not outputs or any(not p.is_file() for p in outputs):
        raise OperationFailed("The operation did not produce any output.")


def _unique(directory: Path, name: str) -> Path:
    """`name`, or `name (2)` etc. if it is already taken, so batch results never overwrite."""
    target = directory / name
    stem, suffix, n = target.stem, target.suffix, 2
    while target.exists():
        target = directory / f"{stem} ({n}){suffix}"
        n += 1
    return target


def _run_each(
    op: Operation, params: Any, inputs: list[Path], ctx: JobContext
) -> tuple[list[Path], FidelityReport]:
    """Batch: run `op` once per input in its own scratch dirs, then collect the results."""
    outputs: list[Path] = []
    report = FidelityReport()
    for i, src in enumerate(inputs):
        part = JobContext(
            job_id=ctx.job_id,
            work_dir=ctx.work_dir / f"file{i}",
            output_dir=ctx.work_dir / f"out{i}",
            report=lambda f, m, i=i: ctx.progress((i + f) / len(inputs), m),  # type: ignore[misc]
        )
        part.output_dir.mkdir(parents=True, exist_ok=True)
        part.work_dir.mkdir(parents=True, exist_ok=True)
        try:
            produced = op.run([src], params, part)
            _require_outputs(produced)
            sub = op.validate_output([src], produced, params)
        except KonvertError as exc:
            if len(inputs) == 1:
                raise
            raise OperationFailed(f"{src.name}: {exc.user_message}") from exc
        final = []
        for out in produced:
            target = _unique(ctx.output_dir, out.name)
            out.replace(target)
            final.append(target)
        outputs.extend(final)
        prefix = f"{src.name}: " if len(inputs) > 1 else ""
        report.ok = report.ok and sub.ok
        report.warnings += [prefix + w for w in sub.warnings]
        if len(inputs) == 1:
            report.details = sub.details
        else:
            report.details[src.name] = sub.details
    return outputs, report
