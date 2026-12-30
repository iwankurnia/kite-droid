#!/usr/bin/env python3
"""Writes Android's property file: the build's own settings with kite-droid's (platform/props.toml) on top.

Android reads its settings from /dev/__properties__ (T1). A single file in bionic's old one-area layout works,
and no property service is needed. The layout is bionic's `prop_area`, `prop_trie_node` and `prop_info`
(libc/system_properties, android-17.0.0_r2). Bionic takes the file only if, as seen inside, it belongs to
user and group 0 and nobody else may write it.
"""

import argparse
import re
import struct
import sys
import tomllib
from collections.abc import Iterable
from pathlib import Path

OURS = Path(__file__).resolve().parent / "props.toml"
# Where an unpacked system image keeps its build's settings. The other partitions' folders are links that
# lead out of the image.
BUILD_PROPS = ("system/build.prop",)

MAGIC = 0x504F5250
VERSION = 0xFC6ED0AB
# Bytes of the whole file. Bionic takes the size from the file.
FILE_SIZE = 256 * 1024
# prop_area: bytes used, serial, magic, version, 28 reserved words; the data follows.
HEADER = struct.Struct("<4I112x")
# prop_trie_node: length of the name part, offset of the value, of the smaller and the larger sibling and of
# the first child; the name part and a zero follow. Offsets count from the start of the data.
NODE = struct.Struct("<5I")
NODE_PROP, NODE_SMALLER, NODE_LARGER, NODE_CHILDREN = 4, 8, 12, 16
# prop_info: a serial word and room for the value; the full name and a zero follow.
SERIAL = struct.Struct("<I")
VALUE_SIZE = 92  # PROP_VALUE_MAX, with the closing zero
SERIAL_LENGTH_SHIFT = 24
# A longer value (read-only properties only) lies elsewhere; the value's room then holds this message for old
# readers and, after it, where the value is, counted from the prop_info.
LONG_FLAG = 1 << 16
LONG_MESSAGE = b"Must use __system_property_read_callback() to read"
LONG_MESSAGE_SIZE = 56


class Problem(Exception):
    """Something the person can act on."""


def read_build_prop(text: str, into: dict[str, str]) -> None:
    """Adds the settings of one build.prop. `key?=value` sets only what nothing has set; imports are skipped:
    they name files of partitions that are not there."""
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(("#", "import ")) or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.endswith("?"):
            into.setdefault(key[:-1].strip(), value)
        else:
            into[key.strip()] = value


def with_ours(build: dict[str, str], ours: dict) -> dict[str, str]:
    """The build's settings with ours on top, and no trace of who the build says it is.

    A fingerprint and the `ro.product.*` names exist once for every partition, and apps may read any of them:
    each gets our value.
    """
    identity = ours["identity"]
    result = dict(build)
    fingerprint = "{brand}/{name}/{device}:{release}/{id}/{number}:{type}/{tags}".format(
        **identity,
        release=result.get("ro.build.version.release", "17"),
        id=result.get("ro.build.id", "unknown"),
        number=result.get("ro.build.version.incremental", "0"),
        type=result.get("ro.build.type", "userdebug"),
        tags=result.get("ro.build.tags", "test-keys"),
    )
    names = re.compile(rf"ro\.product\.(?:\w+\.)?({'|'.join(identity)})")
    for key in list(result):
        if match := names.fullmatch(key):
            result[key] = identity[match[1]]
        elif re.fullmatch(r"ro\.(?:\w+\.)?build\.fingerprint", key):
            result[key] = fingerprint
    result.update({f"ro.product.{key}": value for key, value in identity.items()})
    result["ro.build.fingerprint"] = fingerprint
    result.update(ours["settings"])
    return result


class Area:
    """The data of one property area while it is being filled."""

    def __init__(self) -> None:
        # The root node, which has no name, and bionic's room for a value that is being changed.
        self.data = bytearray(NODE.size + VALUE_SIZE)

    def take(self, content: bytes) -> int:
        """Puts it at the end, on a word boundary; gives its offset."""
        offset = len(self.data)
        self.data += content + bytes(-len(content) % 4)
        return offset

    def word(self, offset: int) -> int:
        return SERIAL.unpack_from(self.data, offset)[0]

    def set_word(self, offset: int, value: int) -> None:
        SERIAL.pack_into(self.data, offset, value)

    def name_at(self, node: int) -> bytes:
        start = node + NODE.size
        return bytes(self.data[start : start + self.word(node)])

    def node(self, link: int, name: bytes) -> int:
        """The node of that name in the tree of siblings hanging at `link`, made if it is not there.

        Bionic orders siblings by the length of the name first, then by its bytes.
        """
        while offset := self.word(link):
            have = self.name_at(offset)
            if have == name:
                return offset
            smaller = (len(name), name) < (len(have), have)
            link = offset + (NODE_SMALLER if smaller else NODE_LARGER)
        offset = self.take(NODE.pack(len(name), 0, 0, 0, 0) + name + b"\0")
        self.set_word(link, offset)
        return offset

    def add(self, key: str, value: str) -> None:
        current = 0
        for part in key.encode().split(b"."):
            if not part:
                raise Problem(f"'{key}' is not a property name")
            current = self.node(current + NODE_CHILDREN, part)
        if self.word(current + NODE_PROP):
            raise Problem(f"'{key}' was set twice")
        self.set_word(current + NODE_PROP, self.info(key, value.encode()))

    def info(self, key: str, value: bytes) -> int:
        name = key.encode() + b"\0"
        if len(value) < VALUE_SIZE:
            serial = len(value) << SERIAL_LENGTH_SHIFT
            return self.take(SERIAL.pack(serial) + value.ljust(VALUE_SIZE, b"\0") + name)
        if not key.startswith("ro."):
            raise Problem(f"'{key}' is longer than {VALUE_SIZE - 1} bytes: only a `ro.` property may be")
        serial = (len(LONG_MESSAGE) << SERIAL_LENGTH_SHIFT) | LONG_FLAG
        message = LONG_MESSAGE.ljust(LONG_MESSAGE_SIZE, b"\0")
        record = self.take(SERIAL.pack(serial) + message.ljust(VALUE_SIZE, b"\0") + name)
        # Bionic adds this to the record's address as an unsigned number: the value must come after it.
        self.set_word(record + SERIAL.size + LONG_MESSAGE_SIZE, self.take(value + b"\0") - record)
        return record


def area(properties: dict[str, str]) -> bytes:
    """The whole property file."""
    filled = Area()
    for key, value in sorted(properties.items()):
        filled.add(key, value)
    used = len(filled.data)
    if used > FILE_SIZE - HEADER.size:
        raise Problem(f"the properties take {used} bytes, more than the file of {FILE_SIZE} holds")
    header = HEADER.pack(used, 0, MAGIC, VERSION)
    return header + bytes(filled.data).ljust(FILE_SIZE - HEADER.size, b"\0")


def properties(android: Path, extra: Iterable[str] = (), ours: Path = OURS) -> dict[str, str]:
    """All settings for the Android unpacked in `android`; `extra` are KEY=VALUE, which win."""
    build: dict[str, str] = {}
    for name in BUILD_PROPS:
        path = android / name
        if not path.is_file():
            raise Problem(f"{path} is not there: run tools/kd fetch first")
        read_build_prop(path.read_text(encoding="utf-8", errors="replace"), build)
    result = with_ours(build, tomllib.loads(ours.read_text(encoding="utf-8")))
    for word in extra:
        key, sign, value = word.partition("=")
        if not sign:
            raise Problem(f"'{word}' is not KEY=VALUE")
        result[key] = value
    return result


def write(path: Path, content: bytes) -> None:
    """Nobody may write it, or bionic refuses it."""
    path.unlink(missing_ok=True)
    path.write_bytes(content)
    path.chmod(0o444)


def main(words: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--android", type=Path, required=True, help="holds system/ and apex/")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("extra", nargs="*", help="KEY=VALUE, over everything else")
    arguments = parser.parse_args(words)
    try:
        chosen = properties(arguments.android, arguments.extra)
        write(arguments.out, area(chosen))
    except (Problem, OSError) as problem:
        print(f"props: {problem}", file=sys.stderr)
        return 1
    print(f"props: {len(chosen)} properties in {arguments.out.name}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
