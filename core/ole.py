"""Read-only access to compound files (OLE2): the container of old Office, Visio, Publisher and
Outlook files. A file system in a file: a table of sectors, a directory and streams."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from core.errors import OperationFailed

MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_END = 0xFFFFFFFC  # this and higher numbers are marks, not sectors
_MAX_ENTRIES = 100_000


@dataclass(frozen=True)
class Entry:
    path: str  # "folder/stream"
    kind: int  # 1 = folder, 2 = stream
    start: int
    size: int


class CompoundFile:
    """`with CompoundFile(path) as ole: ole.read("Contents")`"""

    def __init__(self, path: Path) -> None:
        self._file: BinaryIO = path.open("rb")
        try:
            self._size = path.stat().st_size
            self._load()
        except (struct.error, IndexError, RecursionError) as exc:
            self.close()
            raise OperationFailed("This file is damaged.") from exc
        except BaseException:
            self.close()
            raise

    def __enter__(self) -> CompoundFile:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._file.close()

    def _load(self) -> None:
        head = self._file.read(512)
        if head[:8] != MAGIC:
            raise OperationFailed("This file is damaged.")
        shift, mini_shift = struct.unpack_from("<HH", head, 30)
        if shift not in (9, 12) or mini_shift != 6:
            raise OperationFailed("This file is damaged.")
        self._sector, self._mini = 1 << shift, 1 << mini_shift
        first_dir, _, self._cutoff, first_minifat, _, first_difat, _ = struct.unpack_from(
            "<7I", head, 48
        )
        tables = list(struct.unpack_from("<109I", head, 76))
        seen: set[int] = set()
        while first_difat < _END and first_difat not in seen:  # large files list more tables
            seen.add(first_difat)
            more = struct.unpack(f"<{self._sector // 4}I", self._read_sector(first_difat))
            tables += more[:-1]
            first_difat = more[-1]
        fat = b"".join(self._read_sector(s) for s in tables if s < _END)
        self._fat = struct.unpack(f"<{len(fat) // 4}I", fat)
        minifat = self._chain(first_minifat)
        self._minifat = struct.unpack(f"<{len(minifat) // 4}I", minifat)
        directory = self._chain(first_dir)
        nodes = [directory[i : i + 128] for i in range(0, len(directory) - 127, 128)]
        root = nodes[0]
        self._ministream = self._chain(struct.unpack_from("<I", root, 116)[0])
        self.entries: dict[str, Entry] = {}
        self._walk(nodes, struct.unpack_from("<I", root, 76)[0], "")

    def _walk(self, nodes: list[bytes], first: int, folder: str) -> None:
        """Every folder is a search tree of its own: left, right, and the first child."""
        todo: list[tuple[int, str]] = [(first, folder)]
        seen: set[int] = set()
        while todo:
            number, parent = todo.pop()
            if number >= len(nodes) or number in seen or len(seen) > _MAX_ENTRIES:
                continue
            seen.add(number)
            node = nodes[number]
            length = min(64, struct.unpack_from("<H", node, 64)[0])
            name = node[: max(0, length - 2)].decode("utf-16-le", "replace").replace("/", "_")
            left, right, child = struct.unpack_from("<3I", node, 68)
            start, size = struct.unpack_from("<IQ", node, 116)
            size = size if self._sector == 4096 else size & 0xFFFFFFFF
            todo += [(left, parent), (right, parent)]
            if node[66] in (1, 2):
                path = f"{parent}{name}"
                self.entries[path] = Entry(path, node[66], start, size)
                if node[66] == 1:
                    todo.append((child, f"{path}/"))

    def _read_sector(self, number: int) -> bytes:
        self._file.seek((number + 1) * self._sector)
        return self._file.read(self._sector).ljust(self._sector, b"\0")

    def _chain(self, first: int) -> bytes:
        parts: list[bytes] = []
        seen: set[int] = set()
        while first < _END and first < len(self._fat) and first not in seen:
            seen.add(first)
            parts.append(self._read_sector(first))
            first = self._fat[first]
        return b"".join(parts)

    def exists(self, path: str) -> bool:
        return path in self.entries

    def read(self, path: str) -> bytes:
        entry = self.entries[path]
        if entry.size > self._size:
            raise OperationFailed("This file is damaged.")
        if entry.size >= self._cutoff:
            return self._chain(entry.start)[: entry.size]
        parts: list[bytes] = []
        number, seen = entry.start, set()
        while number < _END and number < len(self._minifat) and number not in seen:
            seen.add(number)
            parts.append(self._ministream[number * self._mini : (number + 1) * self._mini])
            number = self._minifat[number]
        return b"".join(parts)[: entry.size]


def names(path: Path) -> set[str]:
    """Names of all streams and folders, or nothing if the file is damaged."""
    try:
        with CompoundFile(path) as ole:
            return set(ole.entries)
    except OperationFailed:
        return set()
