"""Archives: change the format, and pack files together."""

from __future__ import annotations

import bz2
import gzip
import lzma
import shutil
import stat
import tarfile
import time
import zipfile
import zlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import IO, Any, ClassVar, Literal

from pydantic import BaseModel, Field

from core.adapters import bsdtar
from core.config import get_settings
from core.detect import detect
from core.errors import OperationFailed, ValidationFailed
from core.registry import BaseOperation, FidelityReport, JobContext, register_operation

ZIP, TAR = "application/zip", "application/x-tar"
INPUTS = [
    ZIP, TAR, "application/gzip", "application/x-bzip2", "application/x-xz", "application/zstd",
    "application/x-7z-compressed", "application/vnd.rar", "application/vnd.ms-cab-compressed",
    "application/x-iso9660-image",
]  # fmt: skip
Target = Literal["zip", "tar.gz", "tar.xz", "tar.bz2", "tar"]
_OPENERS: dict[str, Callable[..., Any]] = {
    "gz": gzip.open, "bz2": bz2.open, "xz": lzma.open,
}  # fmt: skip
_CHUNK = 1024 * 1024
_READ_ERRORS = (
    tarfile.TarError, zipfile.BadZipFile, zlib.error, lzma.LZMAError, EOFError, OSError,
    NotImplementedError,
)  # fmt: skip


@dataclass
class Entry:
    name: str  # relative, "/" between folders
    folder: bool
    size: int
    mtime: float
    mode: int


Item = tuple[Entry, Any]  # with a readable stream, or None for a folder


def safe_name(raw: str) -> str:
    """A relative path without drive letters, `..` or empty parts ('' if nothing is left)."""
    parts = [p for p in raw.replace("\\", "/").split("/") if p not in ("", ".", "..")]
    if parts and len(parts[0]) == 2 and parts[0][1] == ":":
        parts = parts[1:]
    return "/".join(p.replace("\x00", "") for p in parts)


class Reader:
    """All files and folders of an archive, one after the other, within the server's limits."""

    def __init__(self, path: Path, work_dir: Path) -> None:
        self.path, self.work_dir = path, work_dir
        self.skipped = 0  # links and devices

    def __iter__(self) -> Iterator[Item]:
        settings = get_settings()
        names: set[str] = set()
        total = count = 0
        try:
            with self._open() as items:
                for entry, stream in items:
                    count += 1
                    if count > settings.max_zip_entries:
                        raise ValidationFailed(
                            f"This archive has too many entries (limit {settings.max_zip_entries})."
                        )
                    entry.name = safe_name(entry.name)
                    if not entry.name or (entry.folder and entry.name in names):
                        continue
                    entry.name = _unused(entry.name, names)
                    names.add(entry.name)
                    counted = _Counted(stream, settings.max_unzipped_bytes - total)
                    yield entry, None if stream is None else counted
                    total += counted.seen
        except (OperationFailed, ValidationFailed):
            raise
        except RuntimeError as exc:  # zipfile: "password required"
            raise OperationFailed("This archive is protected with a password.") from exc
        except _READ_ERRORS as exc:
            raise OperationFailed("This archive is damaged.") from exc

    @contextmanager
    def _open(self) -> Iterator[Iterator[Item]]:
        kind = detect(self.path, self.path.name).extension
        if kind in _OPENERS and not _holds_tar(self.path):
            with _OPENERS[kind](self.path) as stream:  # one compressed file, not an archive
                yield iter([(self._single(), stream)])
        elif kind == "tar" or kind in _OPENERS:
            with tarfile.open(self.path, "r:*") as tar:
                yield self._from_tar(tar)
        elif zipfile.is_zipfile(self.path):
            with zipfile.ZipFile(self.path) as zf:
                yield self._from_zip(zf)
        else:
            with bsdtar.as_tar(self.path, self.work_dir) as tar:
                yield self._from_tar(tar)

    def _single(self) -> Entry:
        return Entry(self.path.stem or "file", False, 0, self.path.stat().st_mtime, 0o644)

    def _from_tar(self, tar: tarfile.TarFile) -> Iterator[Item]:
        for info in tar:
            entry = Entry(info.name, info.isdir(), info.size, info.mtime, info.mode & 0o777)
            if info.isdir():
                yield entry, None
            elif info.isreg():
                yield entry, tar.extractfile(info)
            else:
                self.skipped += 1

    def _from_zip(self, zf: zipfile.ZipFile) -> Iterator[Item]:
        for info in zf.infolist():
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                self.skipped += 1
                continue
            moment = time.mktime((*info.date_time, 0, 0, -1)) if info.date_time[0] > 1980 else 0
            entry = Entry(
                _zip_name(info), info.is_dir(), info.file_size, moment, (mode & 0o777) or 0o644
            )
            if info.is_dir():
                yield entry, None
            else:
                with zf.open(info) as stream:
                    yield entry, stream


def _holds_tar(path: Path) -> bool:
    try:
        with tarfile.open(path, "r:*") as tar:
            return tar.next() is not None  # nothing but zero bytes also counts as a TAR
    except (*_READ_ERRORS, ValueError):
        return False


def _zip_name(info: zipfile.ZipInfo) -> str:
    """Some programs store UTF-8 names without saying so, which would show as `Tiß║┐ng`."""
    if info.flag_bits & 0x800:
        return info.filename
    try:
        return info.filename.encode("cp437").decode("utf-8")
    except UnicodeError:
        return info.filename


def _unused(name: str, names: set[str]) -> str:
    path, n, new = PurePosixPath(name), 2, name
    while new in names:
        new = str(path.with_name(f"{path.stem} ({n}){path.suffix}"))
        n += 1
    return new


class _Counted:
    """Counts what is read, whatever size the archive claims, and stops at the limit."""

    def __init__(self, stream: IO[bytes] | None, limit: int) -> None:
        self.stream, self.limit, self.seen = stream, limit, 0

    def read(self, size: int = _CHUNK) -> bytes:
        assert self.stream is not None
        data = self.stream.read(size)
        self.seen += len(data)
        if self.seen > self.limit:
            raise ValidationFailed("This archive would expand to too much data.")
        return data


class Writer:
    def __init__(self, out: Path, target: str, work_dir: Path) -> None:
        self.work_dir = work_dir
        self.zip = zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) if target == "zip" else None
        mode: Any = "w:" + target.partition(".")[2]
        self.tar = None if self.zip else tarfile.open(out, mode, format=tarfile.PAX_FORMAT)  # noqa: SIM115

    def add(self, entry: Entry, stream: Any) -> None:
        if self.zip is not None:
            moment = time.localtime(max(entry.mtime, 315_619_200))[:6]  # ZIP begins in 1980
            info = zipfile.ZipInfo(entry.name + ("/" if entry.folder else ""), moment)
            kind = stat.S_IFDIR if entry.folder else stat.S_IFREG
            info.external_attr = (kind | entry.mode) << 16 | (0x10 if entry.folder else 0)
            info.compress_type = zipfile.ZIP_DEFLATED
            with self.zip.open(info, "w", force_zip64=entry.size >= 2**31) as target:
                if stream is not None:
                    shutil.copyfileobj(stream, target, _CHUNK)
            return
        assert self.tar is not None
        member = tarfile.TarInfo(entry.name)
        member.mtime, member.mode = entry.mtime, entry.mode
        if stream is None:
            member.type = tarfile.DIRTYPE
            self.tar.addfile(member)
            return
        # TAR states the size first, and the size an archive claims may be wrong.
        self.work_dir.mkdir(parents=True, exist_ok=True)
        copy = self.work_dir / "entry.tmp"
        with copy.open("w+b") as fh:
            shutil.copyfileobj(stream, fh, _CHUNK)
            member.size = fh.tell()
            fh.seek(0)
            self.tar.addfile(member, fh)

    def close(self) -> None:
        for archive in (self.zip, self.tar):
            if archive is not None:
                archive.close()


def contents(path: Path, work_dir: Path) -> tuple[dict[str, tuple[int, int]], int]:
    """({file name: (size, checksum)}, number of links skipped)."""
    reader = Reader(path, work_dir)
    found = {}
    for entry, stream in reader:
        if stream is None:
            continue
        size = crc = 0
        while chunk := stream.read(_CHUNK):
            size, crc = size + len(chunk), zlib.crc32(chunk, crc)
        found[entry.name] = (size, crc)
    return found, reader.skipped


def base_name(path: Path) -> str:
    """`backup.tar.gz` → `backup`."""
    stem = path.stem or "archive"
    return stem[:-4] if stem.lower().endswith(".tar") and len(stem) > 4 else stem


class ConvertParams(BaseModel):
    target: Target = Field("zip", title="Convert to")


@register_operation
class Convert(BaseOperation):
    id: ClassVar[str] = "archive.convert"
    title: ClassVar[str] = "Convert an archive (ZIP, 7z, RAR, TAR…)"
    title_vi: ClassVar[str] = "Chuyển định dạng file nén (ZIP, 7z, RAR, TAR…)"
    group: ClassVar[str] = "archive"
    input_types: ClassVar[list[str]] = INPUTS
    output_types: ClassVar[list[str]] = INPUTS[:5]
    params_schema: ClassVar[type[BaseModel]] = ConvertParams
    per_file: ClassVar[bool] = True

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = ConvertParams.model_validate(params)
        out = ctx.output_dir / f"{base_name(inputs[0])}.{p.target}"
        writer = Writer(out, p.target, ctx.work_dir)
        try:
            count = 0
            for entry, stream in Reader(inputs[0], ctx.work_dir / "read"):
                writer.add(entry, stream)
                count += 1
        finally:
            writer.close()
        if not count:
            raise ValidationFailed("This archive is empty.")
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        """Every file must have the same name, size and checksum as before."""
        work = outputs[0].parent.parent / "check"
        before, skipped = contents(inputs[0], work)
        after, _ = contents(outputs[0], work)
        report = FidelityReport(details={"files": len(after)})
        if before != after:
            report.warnings.append("Some files differ from the original archive.")
        if skipped:
            report.warnings.append(f"{skipped} links or special files were left out.")
        report.ok = not report.warnings
        return report


class PackParams(BaseModel):
    target: Target = Field("zip", title="Format")
    name: str = Field("files", title="Name of the archive", min_length=1, max_length=80,
                      pattern=r'^[^\\/:*?"<>|\x00-\x1f]+$')  # fmt: skip


@register_operation
class Pack(BaseOperation):
    id: ClassVar[str] = "archive.pack"
    title: ClassVar[str] = "Pack files into one archive"
    title_vi: ClassVar[str] = "Nén nhiều file thành một"
    group: ClassVar[str] = "archive"
    input_types: ClassVar[list[str]] = ["*/*"]
    output_types: ClassVar[list[str]] = INPUTS[:5]
    params_schema: ClassVar[type[BaseModel]] = PackParams
    max_inputs: ClassVar[int | None] = None

    def run(self, inputs: list[Path], params: BaseModel, ctx: JobContext) -> list[Path]:
        p = PackParams.model_validate(params)
        out = ctx.output_dir / f"{p.name.strip(' .') or 'files'}.{p.target}"
        writer = Writer(out, p.target, ctx.work_dir)
        names: set[str] = set()
        try:
            for i, path in enumerate(inputs, 1):
                info = path.stat()
                name = _unused(path.name, names)
                names.add(name)
                with path.open("rb") as fh:
                    writer.add(Entry(name, False, info.st_size, info.st_mtime, 0o644), fh)
                ctx.progress(i / len(inputs), f"File {i}/{len(inputs)}")
        finally:
            writer.close()
        return [out]

    def validate_output(
        self, inputs: list[Path], outputs: list[Path], params: BaseModel
    ) -> FidelityReport:
        after, _ = contents(outputs[0], outputs[0].parent.parent / "check")
        ok = sorted(size for size, _ in after.values()) == sorted(p.stat().st_size for p in inputs)
        return FidelityReport(
            ok=ok,
            warnings=[] if ok else ["The archive does not hold every file."],
            details={"files": len(after)},
        )
