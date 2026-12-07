"""Set and remove PDF passwords (AES-256)."""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar

from pydantic import BaseModel, Field
from pydantic.types import JsonValue

from core.adapters import qpdf
from core.errors import ValidationFailed
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation
from plugins.pdf.common import PDF, page_count, stem

PASSWORD: dict[str, JsonValue] = {"format": "password"}


class ProtectParams(BaseModel):
    user_password: str = Field(
        min_length=1, max_length=128, title="Password to open", json_schema_extra=PASSWORD
    )
    owner_password: str = Field(
        "", max_length=128, title="Owner password (optional)", json_schema_extra=PASSWORD
    )
    allow_print: bool = Field(True, title="Allow printing")
    allow_copy: bool = Field(True, title="Allow copying text")
    allow_edit: bool = Field(True, title="Allow editing")


@register_operation
class Protect(BaseOperation):
    id: ClassVar[str] = "pdf.protect"
    title: ClassVar[str] = "Add password"
    title_vi: ClassVar[str] = "Đặt mật khẩu"
    group: ClassVar[str] = "pdf"
    input_types: ClassVar[list[str]] = [PDF]
    output_types: ClassVar[list[str]] = [PDF]
    params_schema: ClassVar[type[BaseModel]] = ProtectParams
    per_file: ClassVar[bool] = True
    secret_params: ClassVar[tuple[str, ...]] = ("user_password", "owner_password")

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = ProtectParams.model_validate(params)
        out = ctx.output_dir / f"{stem(inputs[0])}_protected.pdf"
        qpdf.encrypt(
            inputs[0], out, p.user_password, p.owner_password,
            allow_print=p.allow_print, allow_copy=p.allow_copy, allow_edit=p.allow_edit,
        )  # fmt: skip
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        p = ProtectParams.model_validate(params)
        with qpdf.open_pdf(outputs[0], p.user_password) as pdf:
            ok = pdf.is_encrypted and len(pdf.pages) == page_count(inputs[0])
        return FidelityReport(ok=ok, warnings=[] if ok else ["Encryption could not be verified."])


class UnlockParams(BaseModel):
    password: str = Field(
        min_length=1, max_length=128, title="Password", json_schema_extra=PASSWORD
    )


@register_operation
class Unlock(BaseOperation):
    id: ClassVar[str] = "pdf.unlock"
    title: ClassVar[str] = "Remove password"
    title_vi: ClassVar[str] = "Gỡ mật khẩu"
    group: ClassVar[str] = "pdf"
    input_types: ClassVar[list[str]] = [PDF]
    output_types: ClassVar[list[str]] = [PDF]
    params_schema: ClassVar[type[BaseModel]] = UnlockParams
    per_file: ClassVar[bool] = True
    secret_params: ClassVar[tuple[str, ...]] = ("password",)

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = UnlockParams.model_validate(params)
        with qpdf.open_pdf(inputs[0], p.password) as pdf:
            if not pdf.is_encrypted:
                raise ValidationFailed("This PDF is not password-protected.")
        out = ctx.output_dir / f"{stem(inputs[0])}_unlocked.pdf"
        qpdf.decrypt(inputs[0], out, p.password)
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        with qpdf.open_pdf(outputs[0]) as pdf:  # must open without a password now
            ok = not pdf.is_encrypted
        return FidelityReport(ok=ok, warnings=[] if ok else ["The result is still encrypted."])
