#!/usr/bin/env python3
"""Lists every Android class, method and field our compiled classes refer to, into build/api.txt.

One per line, as the Java virtual machine writes them:

    android/os/Build$VERSION
    android/os/Build$VERSION.RELEASE:Ljava/lang/String;
    android/app/ActivityThread.currentActivityThread:()Landroid/app/ActivityThread;

Beside it, classes.txt lists our own classes, all of them: `ApiCheck` sets each up, so that every handle of
`Hidden` is made and can be checked.

`tests/runtime/ApiCheck.java` then looks each line up in the Android that is running. The class files are read
directly: their format is fixed, and a member that our class inherits from Android can only be found with it.
"""

import argparse
import re
import struct
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OURS = "org/kitedroid/"
# Tags of the constant pool (Java Virtual Machine Specification, 4.4) and the bytes that follow each.
UTF8, CLASS, NAME_AND_TYPE, METHOD_TYPE = 1, 7, 12, 16
MEMBER_TAGS = (9, 10, 11)  # field, method, interface method
SIZES = {3: 4, 4: 4, 5: 8, 6: 8, 7: 2, 8: 2, 9: 4, 10: 4, 11: 4, 12: 4, 15: 3, 16: 2, 17: 4, 18: 4}
SIZES |= {19: 2, 20: 2}
WIDE = (5, 6)  # these take two places in the pool
# Every class has these from `java.lang.Object`, whatever else it is.
OF_OBJECT = ("<init>", "clone", "equals", "finalize", "getClass", "hashCode", "notify", "notifyAll")
OF_OBJECT += ("toString", "wait")


@dataclass(frozen=True)
class Member:
    owner: str
    name: str
    descriptor: str

    def __str__(self) -> str:
        return f"{self.owner}.{self.name}:{self.descriptor}"


@dataclass
class ClassFile:
    name: str
    parent: str
    interfaces: list[str]
    # (name, descriptor) of its own fields and methods.
    declares: set[tuple[str, str]] = field(default_factory=set)
    # (name, descriptor, access flags) of its own methods, in the class file's order.
    methods: list[tuple[str, str, int]] = field(default_factory=list)
    classes: set[str] = field(default_factory=set)
    members: set[Member] = field(default_factory=set)
    descriptors: set[str] = field(default_factory=set)


class Reader:
    def __init__(self, data: bytes):
        self.data = data
        self.at = 0

    def take(self, count: int) -> bytes:
        piece = self.data[self.at : self.at + count]
        if len(piece) != count:
            raise ValueError("a class file ends too early")
        self.at += count
        return piece

    def number(self, count: int = 2) -> int:
        return int.from_bytes(self.take(count))


def parse(data: bytes) -> ClassFile:
    reader = Reader(data)
    if reader.number(4) != 0xCAFEBABE:
        raise ValueError("not a class file")
    reader.take(4)  # version
    pool: dict[int, tuple[int, object]] = {}
    size, index = reader.number(), 1
    while index < size:
        tag = reader.number(1)
        if tag == UTF8:
            pool[index] = (tag, reader.take(reader.number()).decode("utf-8", errors="replace"))
        else:
            raw = reader.take(SIZES[tag])
            values = struct.unpack(f">{len(raw) // 2}H", raw) if len(raw) % 2 == 0 else ()
            pool[index] = (tag, values)
        index += 2 if tag in WIDE else 1

    def text(at: int) -> str:
        return pool[at][1]

    def class_name(at: int) -> str:
        return text(pool[at][1][0])

    reader.take(2)  # access flags
    this = class_name(reader.number())
    parent_index = reader.number()
    parent = class_name(parent_index) if parent_index else ""
    result = ClassFile(this, parent, [class_name(reader.number()) for _ in range(reader.number())])
    for tag, value in pool.values():
        if tag == CLASS:
            result.classes.add(text(value[0]))
        elif tag == METHOD_TYPE:
            result.descriptors.add(text(value[0]))
        elif tag == NAME_AND_TYPE:
            result.descriptors.add(text(value[1]))
        elif tag in MEMBER_TAGS:
            name, descriptor = pool[value[1]][1]
            result.members.add(Member(class_name(value[0]), text(name), text(descriptor)))
    for kind in range(2):  # fields, then methods
        for _ in range(reader.number()):
            access = reader.number()
            name, descriptor = text(reader.number()), text(reader.number())
            result.declares.add((name, descriptor))
            result.descriptors.add(descriptor)
            if kind:
                result.methods.append((name, descriptor, access))
            for _ in range(reader.number()):  # attributes
                reader.take(2)
                reader.take(reader.number(4))
    return result


def is_android(name: str) -> bool:
    """Not ours and not the JDK's. `javax.microedition` (OpenGL) is Android's."""
    if name.startswith(OURS):
        return False
    return name.startswith("javax/microedition/") or not name.startswith(("java/", "javax/"))


def element(name: str) -> str:
    """The class inside an array type, `[[Landroid/os/IBinder;` for one; nothing for a primitive array."""
    if not name.startswith("["):
        return name
    inner = name.lstrip("[")
    return inner[1:-1] if inner.startswith("L") else ""


def types_in(descriptor: str) -> Iterator[str]:
    yield from re.findall(r"L([^;<]+);", descriptor)


def inherited_from(member: Member, ours: dict[str, ClassFile]) -> Member | None:
    """javac names our own class for a member it inherits: the Android class it comes from, if one.

    It is the Android superclass, or else an Android interface of a class that extends nothing. Where that
    guess is wrong, `ApiCheck` reports the member as missing: never the other way round.
    """
    at = ours[member.owner]
    while (member.name, member.descriptor) not in at.declares:
        if at.parent in ours:
            at = ours[at.parent]
            continue
        if is_android(at.parent):
            return Member(at.parent, member.name, member.descriptor)
        if at.parent == "java/lang/Object" and member.name not in OF_OBJECT:
            for interface in at.interfaces:
                if is_android(interface):
                    return Member(interface, member.name, member.descriptor)
        break
    return None


def references(files: list[ClassFile]) -> list[str]:
    ours = {file.name: file for file in files}
    classes: set[str] = set()
    members: set[Member] = set()
    for file in files:
        classes.update(element(name) for name in file.classes)
        for descriptor in file.descriptors | {member.descriptor for member in file.members}:
            classes.update(types_in(descriptor))
        for member in file.members:
            owner = element(member.owner)
            if owner != member.owner:  # `clone` of an array
                continue
            if found := inherited_from(member, ours) if owner in ours else member:
                members.add(found)
    wanted = {name for name in classes if name and is_android(name)}
    listed = {member for member in members if is_android(member.owner)}
    wanted.update(member.owner for member in listed)
    return sorted([*wanted, *map(str, listed)])


def main(words: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--classes", type=Path, default=ROOT / "build/classes")
    parser.add_argument("--into", type=Path, default=ROOT / "build/api.txt")
    arguments = parser.parse_args(words)
    paths = sorted(arguments.classes.rglob("*.class"))
    if not paths:
        print(f"api_check: no classes in {arguments.classes}: build first", file=sys.stderr)
        return 1
    files = [parse(path.read_bytes()) for path in paths]
    lines = references(files)
    ours = sorted(file.name for file in files)
    for path, content in ((arguments.into, lines), (arguments.into.with_name("classes.txt"), ours)):
        path.write_text("".join(f"{line}\n" for line in content), encoding="utf-8")
    print(f"api_check: {len(lines)} references to Android in {arguments.into.name}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
