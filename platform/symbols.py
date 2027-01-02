#!/usr/bin/env python3
"""Where functions are that a library of Android's does not export, read from the debug table it carries
(.gnu_debugdata: an ELF file packed with xz). Each build of Android puts them elsewhere, so they are looked up
in the Android that is there, when its parts are prepared, and handed to our code as KD_HWUI (frames.c, T93).

The library is a file from outside: every offset and size is checked, and an address is only given where the
library's own code is.
"""

import lzma
import struct
from pathlib import Path

LIBRARY = "system/lib64/libhwui.so"
# In the order in which frames.c takes them.
WANTED = (
    "_ZN7android10uirenderer12renderthread12RenderThread13frameCallbackEllll",
    "_ZN7android10uirenderer12renderthread16DummyVsyncSource16requestNextVsyncEv",
    "_ZN7android10uirenderer12renderthread16DummyVsyncSource18drainPendingEventsEv",
)
# No library of Android's, and no debug table of one, comes near this.
LARGEST = 256 * 1024 * 1024
PT_LOAD, PF_X = 1, 1


class Problem(Exception):
    """Something the person can act on."""


def _at(data: bytes, place: int, size: int) -> bytes:
    if place < 0 or size < 0 or place + size > len(data):
        raise Problem("it ends too early, or names a place outside itself")
    return data[place : place + size]


def _values(data: bytes, kind: str, place: int) -> tuple:
    return struct.unpack(kind, _at(data, place, struct.calcsize(kind)))


def _text(data: bytes, place: int) -> str:
    end = data.find(b"\0", place, place + 4096) if 0 <= place < len(data) else -1
    if end < 0:
        raise Problem("it holds a name that does not end")
    return data[place:end].decode("utf-8", errors="replace")


def _header(elf: bytes) -> None:
    if _at(elf, 0, 6) != b"\x7fELF\x02\x01":
        raise Problem("it is not a 64 bit ELF file")


def sections(elf: bytes) -> dict[str, tuple[int, int]]:
    """Each section's place and size in the file."""
    _header(elf)
    table = _values(elf, "<Q", 0x28)[0]
    count, names = _values(elf, "<HH", 0x3C)
    headers = [_values(elf, "<IIQQQQIIQQ", table + 64 * index) for index in range(count)]
    if names >= len(headers):
        raise Problem("it has no table of section names")
    text = headers[names][4]
    return {_text(elf, text + header[0]): (header[4], header[5]) for header in headers}


def code(elf: bytes) -> list[tuple[int, int]]:
    """Where, from the place the library is loaded at, its code lies."""
    _header(elf)
    table = _values(elf, "<Q", 0x20)[0]
    size, count = _values(elf, "<HH", 0x36)
    found = []
    for index in range(count):
        kind, flags, _, address, _, _, memory, _ = _values(elf, "<IIQQQQQQ", table + size * index)
        if kind == PT_LOAD and flags & PF_X:
            found.append((address, address + memory))
    return found


def symbols(elf: bytes) -> dict[str, int]:
    found = sections(elf)
    if ".symtab" not in found or ".strtab" not in found:
        raise Problem("its debug table has no symbols")
    (table, size), (strings, _) = found[".symtab"], found[".strtab"]
    _at(elf, table, size)
    result = {}
    for at in range(table, table + size - 23, 24):
        name, _, _, _, value, _ = _values(elf, "<IBBHQQ", at)
        result[_text(elf, strings + name)] = value
    return result


def _unpacked(packed: bytes) -> bytes:
    unpacker = lzma.LZMADecompressor()
    try:
        data = unpacker.decompress(packed, LARGEST)
    except lzma.LZMAError:
        raise Problem("its debug table cannot be unpacked") from None
    if not unpacker.eof:
        raise Problem("its debug table is cut short, or larger than any")
    return data


def places(library: Path) -> tuple[int, ...]:
    """Where the wanted functions are, from where the library is loaded."""
    try:
        if library.stat().st_size > LARGEST:
            raise Problem("it is larger than any library of Android's")
        elf = library.read_bytes()
        found = sections(elf)
        if ".gnu_debugdata" not in found:
            raise Problem("it carries no debug table")
        known = symbols(_unpacked(_at(elf, *found[".gnu_debugdata"])))
        ranges = code(elf)
        for name in WANTED:
            if not any(start <= known.get(name, -1) < end for start, end in ranges):
                raise Problem(f"it has no function {name} in its code (docs/TRAPS.md, T93)")
    except OSError as error:
        raise Problem(f"{library.name} cannot be read: {error.strerror or error}") from None
    except Problem as problem:
        raise Problem(f"this Android's {library.name} cannot be used: {problem}") from None
    return tuple(known[name] for name in WANTED)


def setting(files: Path) -> str:
    """The value of KD_HWUI for the Android whose folders (`system` among them) are in `files`."""
    return ",".join(f"{place:#x}" for place in places(files / LIBRARY))
