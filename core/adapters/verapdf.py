"""veraPDF (separate process): the reference validator for PDF/A. Replaceable behind this interface."""

from __future__ import annotations

import os
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree

from core.adapters import proc
from core.config import get_settings
from core.errors import OperationFailed


@dataclass(frozen=True)
class Verdict:
    compliant: bool
    failed_rules: list[str] = field(default_factory=list)  # "clause: description", first few only
    failed_checks: int = 0


def available() -> bool:
    return shutil.which(get_settings().verapdf_cmd) is not None


def _temp_option() -> str:
    """Java ignores TMPDIR. Without a usable temporary folder veraPDF cannot unpack the fonts in a
    PDF and reports them as not embedded, so it gets the folder this process may write to."""
    return f'"-Djava.io.tmpdir={tempfile.gettempdir()}"'


def validate(path: Path, level: str) -> Verdict:
    exe = shutil.which(get_settings().verapdf_cmd)
    if exe is None:
        raise OperationFailed("PDF/A validation is not available on this server.")
    code, stdout, _stderr = proc.run_limited(
        [exe, "-f", level, "--format", "xml", str(path)],
        timeout=get_settings().engine_timeout,
        env={**os.environ, "JAVA_TOOL_OPTIONS": _temp_option()},
    )
    try:
        root = ElementTree.fromstring(stdout)  # noqa: S314 - output of our own validator run
    except ElementTree.ParseError as exc:
        raise OperationFailed(f"The PDF/A validator failed (exit code {code}).") from exc
    report = root.find(".//validationReport")
    if report is None:
        raise OperationFailed("The PDF/A validator gave no result.")
    rules: list[str] = []
    checks = 0
    for rule in report.iter("rule"):
        if rule.get("status") != "failed":
            continue
        checks += int(rule.get("failedChecks") or 0)
        text = (rule.findtext("description") or "").strip()
        rules.append(f"{rule.get('clause', '?')}: {text}"[:200])
    return Verdict(report.get("isCompliant") == "true", rules[:5], checks)
