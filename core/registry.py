"""Operation registry. Plugins under `plugins/` register themselves; core never imports them by name."""

from __future__ import annotations

import importlib
import pkgutil
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar, Protocol, runtime_checkable

from pydantic import BaseModel

from core.config import get_settings
from core.detect import extensions_of


class FidelityReport(BaseModel):
    """Result of comparing outputs against inputs (extended in later phases)."""

    ok: bool = True
    warnings: list[str] = []
    details: dict[str, Any] = {}


@dataclass
class JobContext:
    """Handed to operations: scratch dir, output dir and progress reporting."""

    job_id: str
    work_dir: Path
    output_dir: Path
    report: Callable[[float, str], None] = field(default=lambda _p, _m: None)

    def progress(self, fraction: float, message: str = "") -> None:
        """Report progress in [0, 1]."""
        self.report(max(0.0, min(1.0, fraction)), message)


@runtime_checkable
class Operation(Protocol):
    """Contract every operation implements (see docs/ARCHITECTURE.md)."""

    id: ClassVar[str]
    title: ClassVar[str]
    title_vi: ClassVar[str]
    group: ClassVar[str]
    input_types: ClassVar[list[str]]
    output_types: ClassVar[list[str]]
    params_schema: ClassVar[type[BaseModel]]
    min_inputs: ClassVar[int]
    max_inputs: ClassVar[int | None]
    secret_params: ClassVar[tuple[str, ...]]
    per_file: ClassVar[bool]
    needs: ClassVar[list[list[str]]]

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]: ...

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport: ...


class BaseOperation:
    """Optional base with sensible defaults; subclasses set id/title/types/params and implement run."""

    title_vi: ClassVar[str] = ""
    min_inputs: ClassVar[int] = 1
    max_inputs: ClassVar[int | None] = 1
    secret_params: ClassVar[tuple[str, ...]] = ()
    # True = the operation handles ONE input; the pipeline repeats it for every selected file
    # (batch), giving each file its own outputs. `run` and `validate_output` get a single input.
    per_file: ClassVar[bool] = False
    # When not every accepted type will do alone: the files must include one of each of these lists,
    # e.g. [[PDF], [PNG, JPG]]. The page offers the operation only then.
    needs: ClassVar[list[list[str]]] = []

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        return FidelityReport()


class Registry:
    def __init__(self) -> None:
        self._ops: dict[str, Operation] = {}

    def register(self, op: Operation) -> None:
        if op.id in self._ops:
            raise ValueError(f"Duplicate operation id: {op.id}")
        self._ops[op.id] = op

    def get(self, op_id: str) -> Operation | None:
        return self._ops.get(op_id)

    def all(self) -> list[Operation]:
        return sorted(self._ops.values(), key=lambda o: o.id)

    def describe(self) -> list[dict[str, Any]]:
        """JSON-serialisable list for GET /api/operations (frontend builds forms from `params_schema`)."""
        return [
            {
                "id": op.id,
                "title": op.title,
                "title_vi": op.title_vi or op.title,
                "group": op.group,
                "min_inputs": input_bounds(op)[0],
                "max_inputs": input_bounds(op)[1],
                "per_file": op.per_file,
                "input_types": op.input_types,
                "needs": op.needs,
                "output_types": op.output_types,
                "inputs": extensions_of(op.input_types),
                "outputs": extensions_of(op.output_types),
                "params_schema": op.params_schema.model_json_schema(),
            }
            for op in self.all()
        ]

    def scan(self, package: str = "plugins", *, include_debug: bool | None = None) -> None:
        """Import every module under `package`; modules call `register_operation` on import."""
        if include_debug is None:
            include_debug = get_settings().enable_debug_plugins
        pkg = importlib.import_module(package)
        for info in pkgutil.walk_packages(pkg.__path__, prefix=f"{package}."):
            parts = info.name.split(".")[1:]
            if any(p.startswith("_") for p in parts) and not include_debug:
                continue
            importlib.import_module(info.name)


_registry = Registry()


def get_registry() -> Registry:
    return _registry


def register_operation[T: Operation](cls: type[T]) -> type[T]:
    """Class decorator: instantiate and register an operation."""
    _registry.register(cls())
    return cls


def load_plugins() -> Registry:
    """Idempotent entry point used by the API and the worker at startup."""
    _registry.scan()
    return _registry


def accepts(op: Operation, mime: str, extension: str) -> bool:
    """True if `op` takes a file of this MIME type / extension ("*/*" matches anything)."""
    for t in op.input_types:
        if t in ("*", "*/*") or t == mime or t.lower() == extension.lower():
            return True
        if t.endswith("/*") and mime.startswith(t[:-1]):
            return True
    return False


def input_bounds(op: Operation) -> tuple[int, int | None]:
    """(min, max) number of input files; batch operations accept any number from 1."""
    if op.per_file:
        return 1, None
    return op.min_inputs, op.max_inputs
