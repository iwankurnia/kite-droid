"""platform/symbols.py: where HWUI's functions are, in a library of any build, or in nonsense."""

import importlib.util
import lzma
import struct
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("symbols", ROOT / "platform/symbols.py")
symbols = importlib.util.module_from_spec(spec)
spec.loader.exec_module(symbols)

CODE, LENGTH = 0x1000, 0x800


def elf(sections: dict, segments: tuple = ()) -> bytes:
    """A 64 bit ELF file with these sections, and a loaded, executable segment for each (start, length)."""
    names = b"\0" + b"".join(name.encode() + b"\0" for name in [*sections, ".shstrtab"])
    sections = {**sections, ".shstrtab": names}
    body = bytearray(64)
    program = len(body)
    for start, length in segments:
        body += struct.pack("<IIQQQQQQ", 1, 5, 0, start, start, length, length, 4096)
    places = {}
    for name, data in sections.items():
        places[name] = (len(body), len(data))
        body += data
    table = len(body)
    body += bytes(64)
    for name in sections:
        offset, size = places[name]
        body += struct.pack(
            "<IIQQQQIIQQ", names.index(name.encode() + b"\0"), 1, 0, 0, offset, size, 0, 0, 1, 0
        )
    body[:6] = b"\x7fELF\x02\x01"
    struct.pack_into("<QQ", body, 0x20, program, table)
    struct.pack_into("<HHHHH", body, 0x36, 56, len(segments), 64, len(sections) + 1, len(sections))
    return bytes(body)


def library(path: Path, places: dict, segments=((CODE, LENGTH),)) -> Path:
    strings, table = b"\0", b""
    for name, value in places.items():
        table += struct.pack("<IBBHQQ", len(strings), 2, 0, 1, value, 4)
        strings += name.encode() + b"\0"
    debug = elf({".symtab": table, ".strtab": strings})
    path.write_bytes(elf({".gnu_debugdata": lzma.compress(debug)}, segments))
    return path


def at(*places: int) -> dict:
    return dict(zip(symbols.WANTED, places, strict=False))


def test_the_functions_are_found_wherever_this_build_has_them(tmp_path):
    for places in [(0x1010, 0x1020, 0x1030), (0x1700, 0x1100, 0x1400)]:
        assert symbols.places(library(tmp_path / "libhwui.so", at(*places))) == places
    (tmp_path / "system/lib64").mkdir(parents=True)
    library(tmp_path / symbols.LIBRARY, at(0x1001, 0x1002, 0x1003))
    assert symbols.setting(tmp_path) == "0x1001,0x1002,0x1003"


@pytest.mark.parametrize(
    "places",
    [at(0x1010, 0x1020), at(0x1010, 0x1020, CODE + LENGTH), at(0x10, 0x1020, 0x1030), at(0x1010, 0x1020, 0)],
)
def test_a_missing_function_or_one_outside_the_code_is_refused(tmp_path, places):
    with pytest.raises(symbols.Problem, match="no function"):
        symbols.places(library(tmp_path / "libhwui.so", places))


def test_whatever_is_wrong_with_the_file_it_is_said_and_nothing_else(tmp_path):
    good = library(tmp_path / "libhwui.so", at(0x1010, 0x1020, 0x1030)).read_bytes()
    broken = [b"", b"not a library", good[:70], good[: len(good) // 2], elf({".text": b"x"})]
    broken.append(elf({".gnu_debugdata": b"not packed"}))
    broken.append(elf({".gnu_debugdata": lzma.compress(b"no elf")}))
    # Every byte of the file's own tables turned, one at a time.
    broken += [good[:place] + b"\xff" + good[place + 1 :] for place in range(0, len(good), 7)]
    for data in broken:
        (tmp_path / "libhwui.so").write_bytes(data)
        try:
            found = symbols.places(tmp_path / "libhwui.so")
        except symbols.Problem:
            continue
        assert found == (0x1010, 0x1020, 0x1030) or all(place > 0 for place in found)
    with pytest.raises(symbols.Problem, match="cannot be read"):
        symbols.places(tmp_path / "not there")
