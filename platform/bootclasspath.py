"""Android's boot class path, from the lists that the system and each module ship (T5).

Android's own `derive_classpath` crashes outside Android, so this does what it does
(packages/modules/SdkExtensions/derive_classpath, android-17.0.0_r2): the runtime module's list first, then
/system's, then the other modules' in the order of their paths, the order within a list kept. Each
`etc/classpaths/bootclasspath.pb` is a protocol buffer of jars
(packages/modules/common/proto/classpaths.proto).
"""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

LIST = "etc/classpaths/bootclasspath.pb"
RUNTIME_MODULE = "apex/com.android.art"
# The values of `enum Classpath` that a boot class path list may hold.
BOOTCLASSPATH = 1
DEX2OATBOOTCLASSPATH = 3
# The wire formats of protocol buffers that these lists use.
NUMBER, BYTES = 0, 2


class Problem(Exception):
    """Something the person can act on."""


@dataclass
class Jar:
    path: str = ""
    classpath: int = 0
    min_sdk: str = ""
    max_sdk: str = ""


def number(data: bytes, at: int) -> tuple[int, int]:
    """A protocol buffer number at `at`, and where the next thing starts."""
    value = shift = 0
    while at < len(data):
        value |= (data[at] & 0x7F) << shift
        at += 1
        if not data[at - 1] & 0x80:
            return value, at
        shift += 7
    raise Problem("a class path list ends inside a number")


def fields(data: bytes) -> Iterator[tuple[int, int | bytes]]:
    """Field numbers and values of one message."""
    at = 0
    while at < len(data):
        key, at = number(data, at)
        field, wire = key >> 3, key & 7
        value, at = number(data, at)
        if wire == NUMBER:
            yield field, value
        elif wire == BYTES:
            if at + value > len(data):
                raise Problem("a class path list ends too early")
            yield field, data[at : at + value]
            at += value
        else:
            raise Problem(f"a class path list has a field of the unknown kind {wire}")


def read_list(data: bytes) -> list[Jar]:
    """`message ExportedClasspathsJars { repeated Jar jars = 1; }`"""
    jars = []
    for field, value in fields(data):
        if field != 1:
            continue
        jar = Jar()
        for inner, content in fields(value):
            if inner == 1:
                jar.path = content.decode()
            elif inner == 2:
                jar.classpath = content
            elif inner == 3:
                jar.min_sdk = content.decode()
            elif inner == 4:
                jar.max_sdk = content.decode()
        jars.append(jar)
    return jars


def lists(android: Path) -> list[Path]:
    """The lists in the order they are joined."""
    first = [android / RUNTIME_MODULE / LIST, android / "system" / LIST]
    for path in first:
        if not path.is_file():
            raise Problem(f"{path} is not there: run tools/kd fetch first")
    # Sorted as whole paths, as glob(3) does: `com.android.media.swcodec/` comes before `com.android.media/`.
    modules = sorted((android / "apex").glob(f"*/{LIST}"), key=str)
    return first + [path for path in modules if path not in first]


def wanted(jar: Jar, sdk: int) -> bool:
    """Whether a released Android of that SDK level takes this jar. A codename stands for a later one."""
    if jar.min_sdk and (not jar.min_sdk.isdigit() or sdk < int(jar.min_sdk)):
        return False
    return not (jar.max_sdk and jar.max_sdk.isdigit() and sdk > int(jar.max_sdk))


def inside(android: Path, jar: str) -> Path:
    """Where the jar that Android calls `/system/…` or `/apex/…` lies on this computer."""
    return android / jar.lstrip("/")


def classpaths(android: Path, sdk: int) -> tuple[list[str], list[str]]:
    """BOOTCLASSPATH and DEX2OATBOOTCLASSPATH, the second being what the boot image is compiled from."""
    found: dict[int, list[str]] = {BOOTCLASSPATH: [], DEX2OATBOOTCLASSPATH: []}
    for path in lists(android):
        module = path.relative_to(android).parts
        # A module may only name its own jars.
        prefix = f"/apex/{module[1]}/" if module[0] == "apex" else "/"
        for jar in read_list(path.read_bytes()):
            if jar.classpath not in found:
                raise Problem(f"{path} names {jar.path} for a class path that does not belong there")
            if not jar.path.startswith(prefix):
                raise Problem(f"{path} names {jar.path}, which is not its own")
            if not wanted(jar, sdk) or jar.path in found[jar.classpath]:
                continue
            if not inside(android, jar.path).is_file():
                raise Problem(f"{path} names {jar.path}, which is not there")
            found[jar.classpath].append(jar.path)
    return found[BOOTCLASSPATH], found[DEX2OATBOOTCLASSPATH]
