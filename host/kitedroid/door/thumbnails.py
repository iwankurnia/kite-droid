"""The pictures the desktop's file manager made of files (Thumbnail Managing Standard). None are made here.

An app gets a copy in memory: a file of the cache itself, even open for reading, could be opened again for
writing (T121), and the cache is what the person's own programs show. The copy holds the picture alone:
the standard has every thumbnail name its file's whole path in a text beside it (`Thumb::URI`).
"""

import errno
import hashlib
import os
import stat

from gi.repository import GLib

# Larger first. A thumbnail of the largest of these is far smaller than the limit.
SIZES = ("large", "normal")
BYTES_AT_MOST = 4 * 1024 * 1024
PNG = b"\x89PNG\r\n\x1a\n"
# The parts of a PNG that make the picture. Any other may be words.
DRAWN = frozenset((b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"sBIT"))


def without_words(data: bytes) -> bytes:
    """A PNG's picture, and nothing else that the file says."""
    if not data.startswith(PNG):
        raise OSError(errno.ENOENT, "not a picture")
    kept, at = [PNG], len(PNG)
    while at < len(data):
        end = at + 12 + int.from_bytes(data[at : at + 4], "big")
        kind = data[at + 4 : at + 8]
        if end > len(data):
            raise OSError(errno.ENOENT, "not a whole picture")
        if kind in DRAWN:
            kept.append(data[at:end])
        if kind == b"IEND":
            return b"".join(kept)
        at = end
    raise OSError(errno.ENOENT, "not a whole picture")


def found(cache: str, handle: int) -> str:
    """The picture of the open file `handle` that is not older than the file, or "" for none."""
    if not cache:
        return ""
    # Where the open file lies now: no name the app gave is trusted.
    path = os.readlink(f"/proc/self/fd/{handle}")
    # The picture is named after the MD5 sum of the file's address, as GLib writes it.
    try:
        address = GLib.filename_to_uri(path, None)
    except (GLib.Error, ValueError):
        # A name that is no text.
        return ""
    name = hashlib.md5(address.encode(), usedforsecurity=False).hexdigest() + ".png"
    changed = os.fstat(handle).st_mtime_ns
    for size in SIZES:
        picture = os.path.join(cache, size, name)
        try:
            status = os.lstat(picture)
        except OSError:
            continue
        usual = stat.S_ISREG(status.st_mode) and status.st_size <= BYTES_AT_MOST
        # One made before the file was changed shows what it held then.
        if usual and status.st_mtime_ns >= changed:
            return picture
    return ""


def copy(picture: str) -> int:
    """The picture of the file `picture` in a file of memory, at its start."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    source = os.open(picture, flags)
    try:
        if not stat.S_ISREG(os.fstat(source).st_mode):
            raise OSError(errno.ENOENT, "not a picture")
        data = without_words(os.read(source, BYTES_AT_MOST))
    finally:
        os.close(source)
    held = os.memfd_create("thumbnail")
    try:
        os.write(held, data)
        os.lseek(held, 0, os.SEEK_SET)
    except OSError:
        os.close(held)
        raise
    return held
