#!/usr/bin/env python3
"""Makes the exported NDK media functions from runtime/native/ndk_calls.txt, and the jumpers for the rest of
Android's libmediandk.so (docs/media.md, M5.5).

Each line of the table is `ExportedName | our_function | (parameters) -> result`. The C file made here defines
ExportedName, which calls our_function with the same arguments. Every other function of libmediandk.so is
handed on to Android's own library: the assembly file made here has a small jumper for each, and the C file
of names is what ndk_image.c looks up in the real library when it loads.
"""

import argparse
import re
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TABLE = ROOT / "runtime/native/ndk_calls.txt"
NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
ARGUMENT = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\s*$")
STT_FUNC = 2
BINDINGS = (1, 2)  # global, weak


class Problem(Exception):
    """Something the person can act on."""


def read_table(path: Path) -> list[tuple[str, str, str, str, list[str]]]:
    """(exported name, our function, parameters, result, argument names) for each line."""
    calls = []
    seen = set()
    joined = []
    buffer = ""
    start = 0
    for number, raw in enumerate(path.read_text().splitlines(), 1):
        line = raw.split("#", 1)[0].rstrip()
        if not buffer:
            start = number
        if line.endswith("\\"):
            buffer += line[:-1].strip() + " "
            continue
        buffer += line.strip()
        if buffer.strip():
            joined.append((start, buffer))
        buffer = ""
    if buffer.strip():
        raise Problem(f"{path}:{start}: a line ends with a backslash and nothing follows")
    for number, line in joined:
        parts = [part.strip() for part in line.split("|")]
        if len(parts) != 3:
            raise Problem(f"{path}:{number}: expected `Name | our_function | (parameters) -> result`")
        exported, ours, shape = parts
        if not NAME.match(exported) or not NAME.match(ours):
            raise Problem(f"{path}:{number}: not a function name: {exported!r} or {ours!r}")
        if exported in seen:
            raise Problem(f"{path}:{number}: {exported} is in the table twice")
        seen.add(exported)
        if "->" not in shape or not shape.startswith("("):
            raise Problem(f"{path}:{number}: expected `(parameters) -> result`")
        inside, _, result = shape.partition("->")
        inside = inside.strip()[1:-1].strip()
        result = result.strip()
        if not result:
            raise Problem(f"{path}:{number}: no result type")
        arguments = []
        if inside and inside != "void":
            for parameter in inside.split(","):
                match = ARGUMENT.search(parameter.strip())
                if not match:
                    raise Problem(f"{path}:{number}: cannot read the name of {parameter.strip()!r}")
                arguments.append(match.group(1))
        calls.append((exported, ours, inside or "void", result, arguments))
    return calls


def wrappers(calls: list[tuple[str, str, str, str, list[str]]]) -> str:
    lines = [
        "// Made by tools/ndk_calls.py from ndk_calls.txt: the NDK's names, each calling ours.",
        '#include "ndk.h"',
        "",
    ]
    for exported, ours, parameters, result, arguments in calls:
        call = f"{ours}({', '.join(arguments)})"
        body = f"{call};" if result == "void" else f"return {call};"
        lines.append(f"KD_EXPORT {result} {exported}({parameters}) {{ {body} }}")
    return "\n".join(lines) + "\n"


def elf_sections(elf: bytes) -> dict[str, tuple[int, int, int]]:
    """Each section's place, size and linked section in a 64 bit ELF file."""
    table = struct.unpack_from("<Q", elf, 0x28)[0]
    entry, count, names = struct.unpack_from("<HHH", elf, 0x3A)
    headers = [struct.unpack_from("<IIQQQQIIQQ", elf, table + entry * index) for index in range(count)]
    text = headers[names][4]
    return {
        elf[text + header[0] : elf.index(b"\0", text + header[0])].decode(): (header[4], header[5], header[6])
        for header in headers
    }


def exported_functions(library: Path) -> list[str]:
    """The functions a library offers, without the ones the table answers."""
    elf = library.read_bytes()
    found = elf_sections(elf)
    (table, size, _), (strings, _, _) = found[".dynsym"], found[".dynstr"]
    names = set()
    for at in range(table, table + size, 24):
        name, info, _, section, _, _ = struct.unpack_from("<IBBHQQ", elf, at)
        if info & 0xF != STT_FUNC or info >> 4 not in BINDINGS or section == 0:
            continue
        text = elf[strings + name : elf.index(b"\0", strings + name)].decode()
        if text.startswith("__"):
            continue
        names.add(text)
    return sorted(names)


def forward_asm(names: list[str]) -> str:
    lines = [
        "// Made by tools/ndk_calls.py from libmediandk.so: Android's own functions, handed on to it.",
        "    .text",
    ]
    for index, name in enumerate(names):
        lines += [
            f"    .globl {name}",
            f"    .type {name}, @function",
            f"{name}:",
            f"    jmp *kd_forward_slots+{index * 8}(%rip)",
            f"    .size {name}, .-{name}",
        ]
    lines += [
        "    .data",
        "    .globl kd_forward_slots",
        "    .hidden kd_forward_slots",
        "    .balign 8",
        "kd_forward_slots:",
    ]
    lines += ["    .quad kd_forward_missing"] * len(names)
    return "\n".join(lines) + "\n"


def forward_names(names: list[str]) -> str:
    lines = [
        "// Made by tools/ndk_calls.py from libmediandk.so: the names of Android's own functions, handed on.",
        "const char *const kd_forward_names[] = {",
    ]
    lines += [f'    "{name}",' for name in names]
    lines += ["};", f"const unsigned kd_forward_count = {len(names)};"]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--into", type=Path, required=True, help="the C file of exported functions")
    parser.add_argument("--forward-lib", type=Path, help="Android's libmediandk.so")
    parser.add_argument("--forward-asm", type=Path, help="the assembly file of jumpers")
    parser.add_argument("--forward-names", type=Path, help="the C file of names for ndk_image.c")
    arguments = parser.parse_args()
    calls = read_table(TABLE)
    arguments.into.parent.mkdir(parents=True, exist_ok=True)
    arguments.into.write_text(wrappers(calls))
    if arguments.forward_lib:
        if not (arguments.forward_asm and arguments.forward_names):
            raise SystemExit("--forward-lib needs --forward-asm and --forward-names")
        ours = {call[0] for call in calls}
        names = [name for name in exported_functions(arguments.forward_lib) if name not in ours]
        arguments.forward_asm.parent.mkdir(parents=True, exist_ok=True)
        arguments.forward_asm.write_text(forward_asm(names))
        arguments.forward_names.parent.mkdir(parents=True, exist_ok=True)
        arguments.forward_names.write_text(forward_names(names))


if __name__ == "__main__":
    main()
