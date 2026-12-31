#!/usr/bin/env python3
"""Where functions are that a library of Android's does not export, read from the debug table it carries
(.gnu_debugdata: an ELF file packed with xz), written as a C header. The library is pinned, so the places are
too; a new one is read again, and a name that has gone stops the build."""

import lzma
import struct
import sys
from pathlib import Path

WANTED = {
    "FRAME_CALLBACK": "_ZN7android10uirenderer12renderthread12RenderThread13frameCallbackEllll",
    "REQUEST_NEXT_VSYNC": "_ZN7android10uirenderer12renderthread16DummyVsyncSource16requestNextVsyncEv",
    "DRAIN_PENDING_EVENTS": "_ZN7android10uirenderer12renderthread16DummyVsyncSource18drainPendingEventsEv",
}


def sections(elf: bytes) -> dict[str, tuple[int, int]]:
    """Each section's place and size in a 64 bit ELF file."""
    table = struct.unpack_from("<Q", elf, 0x28)[0]
    count, names = struct.unpack_from("<HH", elf, 0x3C)
    headers = [struct.unpack_from("<IIQQQQIIQQ", elf, table + 64 * index) for index in range(count)]
    text = headers[names][4]
    return {
        elf[text + header[0] : elf.index(b"\0", text + header[0])].decode(): (header[4], header[5])
        for header in headers
    }


def symbols(elf: bytes) -> dict[str, int]:
    found = sections(elf)
    (table, size), (strings, _) = found[".symtab"], found[".strtab"]
    result = {}
    for at in range(table, table + size, 24):
        name, _, _, _, value, _ = struct.unpack_from("<IBBHQQ", elf, at)
        result[elf[strings + name : elf.index(b"\0", strings + name)].decode()] = value
    return result


def header(library: Path) -> str:
    elf = library.read_bytes()
    place, size = sections(elf)[".gnu_debugdata"]
    known = symbols(lzma.decompress(elf[place : place + size]))
    lines = [f"// Made by tools/symbols.py from {library.name}: places from where the library is loaded."]
    for wanted, name in WANTED.items():
        if not known.get(name):
            raise SystemExit(f"{library} no longer has {name}: see docs/TRAPS.md, T93")
        lines.append(f"#define HWUI_{wanted} {known[name]:#x}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    library, into = map(Path, sys.argv[1:3])
    into.parent.mkdir(parents=True, exist_ok=True)
    into.write_text(header(library))
