"""Landlock: the Linux kernel's own way for a program to give up file and network access.

`restrict` is called by a child process on itself before it opens an untrusted file. From then on
that process, and every engine it starts, can only touch the paths it was given. It needs no root,
no extra package and no container option, and it cannot be undone.

What it does not do: it is not a virtual machine. A bug in the kernel itself, UDP traffic, and CPU or
memory use are outside its reach (the container limits and the network without internet cover those).
"""

from __future__ import annotations

import ctypes
import os
import stat
import sys
import tempfile
from collections.abc import Iterable
from pathlib import Path

_CREATE_RULESET, _ADD_RULE, _RESTRICT_SELF = 444, 445, 446  # the same on every architecture
_RULE_PATH_BENEATH = 1
_PR_SET_NO_NEW_PRIVS = 38

_EXECUTE, _WRITE_FILE, _READ_FILE, _READ_DIR = 1 << 0, 1 << 1, 1 << 2, 1 << 3
_REMOVE_DIR, _REMOVE_FILE = 1 << 4, 1 << 5
_MAKE_CHAR, _MAKE_DIR, _MAKE_REG, _MAKE_SOCK = 1 << 6, 1 << 7, 1 << 8, 1 << 9
_MAKE_FIFO, _MAKE_BLOCK, _MAKE_SYM = 1 << 10, 1 << 11, 1 << 12
_REFER, _TRUNCATE = 1 << 13, 1 << 14  # ABI 2, ABI 3

_READ = _EXECUTE | _READ_FILE | _READ_DIR
_CHANGE = (
    _WRITE_FILE | _REMOVE_DIR | _REMOVE_FILE | _MAKE_DIR | _MAKE_REG | _MAKE_SOCK | _MAKE_FIFO
    | _REFER | _TRUNCATE
)  # fmt: skip
_ON_FILES = (
    _EXECUTE | _WRITE_FILE | _READ_FILE | _TRUNCATE
)  # the only rights a plain file can carry

_NET_BIND_CONNECT_TCP = 0b11  # ABI 4
_SCOPE_ABSTRACT_SOCKETS_AND_SIGNALS = 0b11  # ABI 6

# Programs, libraries, fonts and settings. Deliberately not here: /home, /root, /run, /tmp, /var.
_SYSTEM = (
    "/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/opt", "/etc", "/proc", "/sys",
    "/var/cache/fontconfig", "/var/lib/ghostscript",
)  # fmt: skip


active = 0  # the ABI this process is restricted with; 0 when it is not


class _RulesetAttr(ctypes.Structure):
    _fields_ = [
        ("fs", ctypes.c_uint64),
        ("net", ctypes.c_uint64),
        ("scoped", ctypes.c_uint64),
    ]


class _PathAttr(ctypes.Structure):
    _pack_ = 1
    _layout_ = "ms"
    _fields_ = [("allowed", ctypes.c_uint64), ("parent_fd", ctypes.c_int32)]


def abi() -> int:
    """Landlock version of the running kernel; 0 when it is missing or switched off."""
    if sys.platform != "linux":
        return 0
    libc = ctypes.CDLL(None, use_errno=True)
    return max(0, int(libc.syscall(_CREATE_RULESET, None, ctypes.c_size_t(0), 1)))


def restrict(*, read: Iterable[Path], write: Iterable[Path], links: Iterable[Path] = ()) -> int:
    """Limit this process to the system folders plus `read`, `write` and `links`; returns the ABI.

    `links` are writable folders where symbolic links may also be made (scratch space only: a link
    in a result folder could point somewhere the caller did not mean to hand out).
    Returns 0 and changes nothing when the kernel has no Landlock.
    """
    version = abi()
    if version == 0:
        return 0
    known = _READ | _CHANGE | _MAKE_CHAR | _MAKE_BLOCK | _MAKE_SYM
    if version < 2:
        known &= ~_REFER
    if version < 3:
        known &= ~_TRUNCATE
    libc = ctypes.CDLL(None, use_errno=True)
    attr = _RulesetAttr(
        fs=known,
        net=_NET_BIND_CONNECT_TCP if version >= 4 else 0,
        scoped=_SCOPE_ABSTRACT_SOCKETS_AND_SIGNALS if version >= 6 else 0,
    )
    size = 8 if version < 4 else 16 if version < 6 else 24
    ruleset = libc.syscall(_CREATE_RULESET, ctypes.byref(attr), ctypes.c_size_t(size), 0)
    if ruleset < 0:
        raise OSError(ctypes.get_errno(), "landlock_create_ruleset")
    try:
        for path in (*map(Path, _SYSTEM), Path(sys.prefix), Path(sys.base_prefix), *read):
            _allow(libc, ruleset, path, _READ & known)
        for path in write:
            _allow(libc, ruleset, path, (_READ | _CHANGE) & known)
        for path in links:
            _allow(libc, ruleset, path, (_READ | _CHANGE | _MAKE_SYM) & known)
        _allow(libc, ruleset, Path("/dev"), (_READ_FILE | _READ_DIR | _WRITE_FILE) & known)
        _allow(libc, ruleset, Path("/dev/shm"), (_READ | _CHANGE) & known)  # noqa: S108
        # LibreOffice always puts its control socket straight into /tmp. It may create it, but not
        # remove it again (that right would cover everything below /tmp), so the worker does. It can
        # neither read nor write files there.
        _allow(libc, ruleset, Path("/tmp"), _MAKE_SOCK)  # noqa: S108
        if libc.prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
            raise OSError(ctypes.get_errno(), "no_new_privs")
        if libc.syscall(_RESTRICT_SELF, ruleset, 0) != 0:
            raise OSError(ctypes.get_errno(), "landlock_restrict_self")
    finally:
        os.close(ruleset)
    global active
    active = version
    return version


def _allow(libc: ctypes.CDLL, ruleset: int, path: Path, rights: int) -> None:
    if sys.platform != "linux":
        return
    try:
        fd = os.open(path, os.O_PATH | os.O_CLOEXEC)
    except FileNotFoundError:
        return  # not on this system, so there is nothing to allow
    try:
        if not stat.S_ISDIR(os.fstat(fd).st_mode):
            rights &= _ON_FILES
        attr = _PathAttr(allowed=rights, parent_fd=fd)
        if libc.syscall(_ADD_RULE, ruleset, _RULE_PATH_BENEATH, ctypes.byref(attr), 0) != 0:
            raise OSError(ctypes.get_errno(), "landlock_add_rule")
    finally:
        os.close(fd)


def _self_test() -> int:
    """`python -m core.sandbox`: tell an administrator whether this machine can lock jobs in."""
    with tempfile.TemporaryDirectory() as tmp:
        secret = Path(tmp) / "secret"
        secret.write_text("x")
        version = restrict(read=[], write=[])
        if version == 0:
            print(
                "Landlock is not available here: jobs run in their own process, but not locked in."
            )
            return 1
        try:
            secret.read_text()
        except PermissionError:
            network = "files and TCP connections" if version >= 4 else "files (not TCP connections)"
            print(f"Landlock version {version} works: jobs are locked in, {network}.")
            sys.stdout.flush()
            os._exit(0)  # the temporary folder can no longer be removed from in here
        print("Landlock did not block a file. Do not rely on it here.")
        return 1


if __name__ == "__main__":
    sys.exit(_self_test())
