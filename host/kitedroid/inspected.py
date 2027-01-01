"""What `Inspect` said of a package, checked field by field. It ran a hostile file, so nothing it prints is
believed: a wrong type, a length out of bounds or a name that is not one ends the install."""

import json
import re
import zlib
from dataclasses import dataclass

from .paths import Problem, check_app_id

MARK = b"KDINSPECT "
# Android's package names; narrower than what may be an app id.
PACKAGE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+")
NAMES = re.compile(r"[A-Za-z0-9_.+-]{1,255}")
DIGEST = re.compile(r"[0-9a-f]{64}")
SPLIT = re.compile(r"[A-Za-z0-9_.]{1,200}")
ABI = re.compile(r"[A-Za-z0-9_-]{1,32}")
LANGUAGE_TAG = re.compile(r"[A-Za-z]{2,8}(-[A-Za-z0-9]{1,8}){0,4}")
MOST_LANGUAGES = 200
MOST_PARTS = 100
MOST_LISTED = 1000
MOST_SIGNERS = 20
LONGEST_LABEL = 100
TYPE = re.compile(r"[a-z0-9*][a-z0-9.+_-]{0,99}/[a-z0-9*][a-z0-9.+_-]{0,99}")
SCHEME = re.compile(r"mailto|tel|geo|http|https")
ICON_BYTES = 1100 * 1024
ICON_PIXELS = 512

BROKEN = "the package could not be checked (what came out of the check was not as expected)"


@dataclass(frozen=True)
class Part:
    """One .apk file: a package's base, or one of its splits."""

    package: str
    version_code: int
    split: str | None
    signers: tuple[str, ...]
    past_signers: tuple[str, ...]
    debug_key: bool
    abis: tuple[str, ...]


@dataclass(frozen=True)
class App:
    """What the base says of the app, fit to show to a person."""

    label: str
    # By language tag, only those that differ from `label`.
    labels: dict[str, str]
    # Android's category, -1 where the app says none.
    category: int
    # 0xAARRGGBB behind the icon while the app starts, or 0.
    splash: int
    version_name: str
    min_sdk: int
    target_sdk: int
    permissions: tuple[str, ...]
    features: tuple[str, ...]
    # The types its screens offer to open, to edit and to take when shared, such as "image/*"; those it
    # takes several of at once; and the schemes of the links it claims.
    opens: tuple[str, ...] = ()
    edits: tuple[str, ...] = ()
    sends: tuple[str, ...] = ()
    sends_many: tuple[str, ...] = ()
    links: tuple[str, ...] = ()


@dataclass(frozen=True)
class Said:
    runtime_sdk: int
    parts: tuple[Part, ...]
    # None where no part is a base.
    app: App | None


def printable(text: str, longest: int = LONGEST_LABEL) -> str:
    """No control or direction characters: they would reach the person's terminal or menu."""
    return "".join(c for c in text if c.isprintable())[:longest].strip()


def answer(output: bytes) -> dict:
    """The one JSON object after the last mark. Raises the package's fault where it says one."""
    at = output.rfind(MARK)
    if at < 0:
        raise Problem(BROKEN)
    try:
        said = json.loads(output[at + len(MARK) :].split(b"\n", 1)[0])
    except (ValueError, RecursionError):
        raise Problem(BROKEN) from None
    if not isinstance(said, dict):
        raise Problem(BROKEN)
    if "error" in said:
        raise Problem(f"this package is refused: {printable(str(said['error']), 200)}")
    return said


def _get(said: dict, name: str, kind: type):
    value = said.get(name)
    # bool is an int to Python, and no number here is.
    if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
        raise Problem(BROKEN)
    return value


def _list(said: dict, name: str, pattern: re.Pattern, most: int) -> tuple[str, ...]:
    values = _get(said, name, list)
    if len(values) > most or not all(isinstance(v, str) and pattern.fullmatch(v) for v in values):
        raise Problem(BROKEN)
    return tuple(values)


def _number(said: dict, name: str) -> int:
    value = _get(said, name, int)
    if not 0 <= value < 2**63:
        raise Problem(BROKEN)
    return value


def _part(said) -> Part:
    if not isinstance(said, dict):
        raise Problem(BROKEN)
    package = _get(said, "package", str)
    if len(package) > 223 or not PACKAGE.fullmatch(package):
        raise Problem("this package is refused: its package name is not one that an app may have")
    check_app_id(package)
    split = said.get("split")
    if split is not None and not (isinstance(split, str) and SPLIT.fullmatch(split)):
        raise Problem(BROKEN)
    signers = _list(said, "signers", DIGEST, MOST_SIGNERS)
    if not signers:
        raise Problem("this package is refused: it is not signed")
    return Part(
        package,
        _number(said, "version_code"),
        split,
        signers,
        _list(said, "past_signers", DIGEST, MOST_SIGNERS),
        _get(said, "debug_key", bool),
        _list(said, "abis", ABI, 20),
    )


def _bounded(said: dict, name: str, low: int, high: int) -> int:
    value = _get(said, name, int)
    if not low <= value < high:
        raise Problem(BROKEN)
    return value


def _labels(said: dict) -> dict[str, str]:
    given = _get(said, "labels", dict)
    if len(given) > MOST_LANGUAGES:
        raise Problem(BROKEN)
    found = {}
    for tag, name in given.items():
        if not (LANGUAGE_TAG.fullmatch(tag) and isinstance(name, str)):
            raise Problem(BROKEN)
        if name := printable(name):
            found[tag] = name
    return found


def _app(said) -> App:
    if not isinstance(said, dict):
        raise Problem(BROKEN)
    return App(
        printable(_get(said, "label", str)),
        _labels(said),
        _bounded(said, "category", -1, 100),
        _bounded(said, "splash", -(2**31), 2**32) & 0xFFFFFFFF,
        printable(_get(said, "version_name", str)),
        _number(said, "min_sdk"),
        _number(said, "target_sdk"),
        _list(said, "permissions", NAMES, MOST_LISTED),
        _list(said, "features", NAMES, MOST_LISTED),
        _list(said, "opens", TYPE, MOST_LISTED),
        _list(said, "edits", TYPE, MOST_LISTED),
        _list(said, "sends", TYPE, MOST_LISTED),
        _list(said, "sends_many", TYPE, MOST_LISTED),
        _list(said, "links", SCHEME, 10),
    )


def check(said: dict, parts: int) -> Said:
    """`parts` is how many files it was given: it has to say something of each."""
    listed = _get(said, "parts", list)
    if len(listed) != parts or parts > MOST_PARTS:
        raise Problem(BROKEN)
    return Said(
        _number(said, "runtime_sdk"),
        tuple(map(_part, listed)),
        _app(said["app"]) if "app" in said else None,
    )


def check_icon(data: bytes) -> bytes:
    """A PNG of a sensible size, by its chunks alone. It is not decoded here."""
    bad = Problem("the package could not be checked (its icon is not a sound picture)")
    if len(data) > ICON_BYTES or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise bad
    at, first = 8, True
    while at + 12 <= len(data):
        length = int.from_bytes(data[at : at + 4], "big")
        kind = data[at + 4 : at + 8]
        end = at + 12 + length
        stated = int.from_bytes(data[end - 4 : end], "big")
        if end > len(data) or zlib.crc32(data[at + 4 : end - 4]) != stated:
            raise bad
        if first:
            width = int.from_bytes(data[at + 8 : at + 12], "big")
            height = int.from_bytes(data[at + 12 : at + 16], "big")
            sensible = 0 < width <= ICON_PIXELS and 0 < height <= ICON_PIXELS
            if kind != b"IHDR" or length != 13 or not sensible:
                raise bad
        if kind == b"IEND":
            if end != len(data):
                raise bad
            return data
        at, first = end, False
    raise bad
