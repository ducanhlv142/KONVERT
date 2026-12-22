"""Foreground/background separation with U²-Net through ONNX Runtime. Replaceable behind this interface.

The model files are NOT fetched silently: a server administrator installs them once with
`python -m core.adapters.matting --download` (checksums are pinned below). U²-Net is Apache-2.0.
"""

from __future__ import annotations

import hashlib
import sys
import urllib.request
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import Any

import numpy as np
from PIL import Image

from core.config import get_settings
from core.errors import OperationFailed

_RELEASE = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/"
_SIZE = 320  # input size U²-Net was trained with
_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


@dataclass(frozen=True)
class Model:
    file: str
    sha256: str
    megabytes: int


MODELS = {
    "fast": Model("u2netp.onnx", "309c8469258dda742793dce0ebea8e6dd393174f89934733ecc8b14c76f4ddd8", 5),
    "quality": Model("u2net.onnx", "8d10d2f3bb75ae3b6d527c77944fc5e7dcd94b29809d47a739a7a728a912b491", 176),
}  # fmt: skip


def models_dir() -> Path:
    configured = get_settings().models_dir
    return Path(configured) if configured else Path.home() / ".konvert" / "models"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


@lru_cache(maxsize=4)
def _verified(path: str, mtime: float, size: int) -> bool:
    """Checksum of a model file, remembered until the file changes."""
    return _sha256(Path(path)) == next(
        m.sha256 for m in MODELS.values() if m.file == Path(path).name
    )


def model_path(name: str) -> Path:
    model = MODELS[name]
    path = models_dir() / model.file
    if not path.is_file():
        raise OperationFailed(
            f"The “{name}” background-removal model is not installed on this server "
            f"({model.megabytes} MB). An administrator can install it with "
            "“python -m core.adapters.matting --download”."
        )
    stat = path.stat()
    if not _verified(str(path), stat.st_mtime, stat.st_size):
        raise OperationFailed("The background-removal model file is damaged. Install it again.")
    return path


def available(name: str = "fast") -> bool:
    try:
        model_path(name)
        import onnxruntime  # noqa: F401
    except (OperationFailed, ImportError):
        return False
    return True


_sessions: dict[str, Any] = {}
_lock = Lock()


def _session(name: str) -> Any:
    path = str(model_path(name))  # checked on every call: a removed or damaged file is never used
    with _lock:
        if path not in _sessions:
            import onnxruntime as ort

            options = ort.SessionOptions()
            options.intra_op_num_threads = 2
            options.log_severity_level = 3
            _sessions[path] = ort.InferenceSession(
                path, options, providers=["CPUExecutionProvider"]
            )
        return _sessions[path]


def alpha(rgb: Image.Image, name: str = "fast") -> np.ndarray:
    """Foreground probability (0..1, float32) for an RGB image, at the image's own size."""
    session = _session(name)
    small = rgb.convert("RGB").resize((_SIZE, _SIZE), Image.Resampling.LANCZOS)
    data = np.asarray(small, dtype=np.float32)
    data = data / max(float(data.max()), 1e-6)
    data = ((data - _MEAN) / _STD).transpose(2, 0, 1)[None].astype(np.float32)
    out = session.run(None, {session.get_inputs()[0].name: data})[0][0, 0]
    out = (out - out.min()) / max(float(out.max() - out.min()), 1e-6)
    mask = Image.fromarray((out * 255).astype(np.uint8), "L")
    full = mask.resize(rgb.size, Image.Resampling.LANCZOS)
    return np.asarray(full, dtype=np.float32) / 255.0


def download(name: str) -> Path:
    """Fetch one model over HTTPS and keep it only if the pinned checksum matches."""
    model = MODELS[name]
    target = models_dir() / model.file
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file() and _sha256(target) == model.sha256:
        return target  # already installed
    tmp = target.with_suffix(".part")
    with urllib.request.urlopen(_RELEASE + model.file, timeout=60) as resp, tmp.open("wb") as fh:  # noqa: S310
        while chunk := resp.read(1 << 20):
            fh.write(chunk)
    if _sha256(tmp) != model.sha256:
        tmp.unlink(missing_ok=True)
        raise OperationFailed(f"{model.file}: checksum does not match, file discarded.")
    tmp.replace(target)
    return target


if __name__ == "__main__":
    wanted = [a for a in sys.argv[1:] if a in MODELS] or list(MODELS)
    if "--download" not in sys.argv:
        print(f"usage: python -m core.adapters.matting --download [{'|'.join(MODELS)}]")
        raise SystemExit(2)
    for model_name in wanted:
        print(f"{model_name}: {download(model_name)}")
