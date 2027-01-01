"""Opening files so that the kernel itself refuses every way out, by `openat2` (Linux 5.6).

There is no weaker way: checking a path first and opening it afterwards lets the app swap it in between.
"""

import ctypes
import errno
import os

from ..paths import Problem

_OPENAT2 = 437  # the same number on x86_64 and arm64
_RENAME_NOREPLACE = 1
_NO_MAGICLINKS, _NO_SYMLINKS, _BENEATH = 0x02, 0x04, 0x08
_libc = ctypes.CDLL(None, use_errno=True)


class _How(ctypes.Structure):
    _fields_ = [("flags", ctypes.c_uint64), ("mode", ctypes.c_uint64), ("resolve", ctypes.c_uint64)]


def _open(folder: int, path: str, flags: int, resolve: int) -> int:
    how = _How(flags | os.O_CLOEXEC, 0, resolve)
    name = os.fsencode(path)
    if b"\0" in name:
        raise ValueError("a name with a NUL")
    # EAGAIN: something was renamed while ".." was being walked, and the kernel cannot tell where it is.
    for _ in range(64):
        handle = _libc.syscall(
            ctypes.c_long(_OPENAT2),
            ctypes.c_int(folder),
            ctypes.c_char_p(name),
            ctypes.byref(how),
            ctypes.c_size_t(ctypes.sizeof(how)),
        )
        if handle >= 0:
            return handle
        error = ctypes.get_errno()
        if error != errno.EAGAIN:
            break
    if error == errno.ENOSYS:
        raise Problem("This kernel cannot open files safely (no openat2). kite-droid needs Linux 5.6.")
    raise OSError(error, os.strerror(error))


def below(folder: int, rel: str, flags: int) -> int:
    """`rel` inside the open folder `folder`. Links may lead anywhere inside it and nowhere else."""
    return _open(folder, rel or ".", flags, _BENEATH | _NO_MAGICLINKS)


def exactly(path: str, flags: int) -> int:
    """The absolute `path` as it was when it was picked: a link put anywhere on the way is refused."""
    return _open(-100, path, flags, _NO_SYMLINKS | _NO_MAGICLINKS)  # AT_FDCWD


def rename_new(folder: int, old: str, new: str) -> None:
    """Renames within an open folder, never over something that is there."""
    if not _libc.renameat2(folder, os.fsencode(old), folder, os.fsencode(new), _RENAME_NOREPLACE):
        return
    error = ctypes.get_errno()
    if error != errno.EINVAL:  # a file system that cannot promise it: look first
        raise OSError(error, os.strerror(error))
    try:
        os.stat(new, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        os.rename(old, new, src_dir_fd=folder, dst_dir_fd=folder)
    else:
        raise OSError(errno.EEXIST, os.strerror(errno.EEXIST))
