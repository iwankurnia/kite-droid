"""The outer zip of `.apks`, `.xapk` and `.apkm` bundles. It is the one part of a package that the desktop
side reads itself, so nothing in it is believed: names are checked and never used as paths, and sizes are
counted while unpacking."""

import errno
import os
import re
import stat
import struct
import zipfile
import zlib
from pathlib import Path

from .inspected import Part
from .paths import Problem

MOST_ENTRIES = 5000
MOST_APKS = 100
# What all of a bundle may unpack to.
UNPACKED = 4 * 1024**3
PIECE = 1024 * 1024
# The list of files at a zip's end is read as a whole, before anything can be counted. The kind of zip that
# Android takes has 65535 files at most.
LARGEST_LIST = 16 * 1024**2
# Where that list is said to end: these four bytes, and its size 12 bytes on. The zip's comment, of up to
# 65535 bytes, comes after it. The larger kind of zip has a mark of its own just before.
END, END_LENGTH, LARGER_KIND = b"PK\5\6", 22, b"PK\6\7"

# What Android reads. Of the others LZMA lets the file say how much memory it needs, up to 4 GiB.
COMPRESSIONS = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)

# What zipfile raises for a file that is not in order.
DAMAGED = (
    zipfile.BadZipFile,
    zlib.error,
    struct.error,
    ValueError,
    OverflowError,
    RuntimeError,
    EOFError,
)
BROKEN = "it is not a whole zip file: broken, cut off or not a package"

# Android's names for the parts of a density, and what each is in dots per inch.
DENSITIES = {"ldpi": 120, "mdpi": 160, "tvdpi": 213, "hdpi": 240, "xhdpi": 320, "xxhdpi": 480, "xxxhdpi": 640}
ABIS = {"x86_64", "x86", "arm64_v8a", "armeabi_v7a", "armeabi", "riscv64", "mips", "mips64"}
LANGUAGE = re.compile(r"[a-z]{2,3}")


def _refuse(why: str) -> Problem:
    return Problem(f"this package is refused: {why}")


def _check_list(file: Path) -> None:
    with file.open("rb") as zip_file:
        size = zip_file.seek(0, os.SEEK_END)
        zip_file.seek(max(0, size - 65535 - END_LENGTH - 20))
        tail = zip_file.read()
    # Any of them may be the one that is believed.
    for end in re.finditer(re.escape(END), tail):
        if int.from_bytes(tail[end.start() + 12 : end.start() + 16], "little") > LARGEST_LIST:
            raise _refuse("it holds too many files")
    if LARGER_KIND in tail:
        raise _refuse("it holds too many files")


def open_zip(file: Path) -> zipfile.ZipFile:
    _check_list(file)
    try:
        return zipfile.ZipFile(file)
    except DAMAGED:
        raise _refuse(BROKEN) from None


def is_package(file: Path) -> bool:
    """Is it one .apk, rather than a bundle of them?"""
    with open_zip(file) as zip_file:
        return "AndroidManifest.xml" in zip_file.namelist()


def check_entries(entries: list[zipfile.ZipInfo]) -> None:
    if len(entries) > MOST_ENTRIES:
        raise _refuse("it holds too many files")
    seen = set()
    for entry in entries:
        name = entry.orig_filename
        steps = name.split("/")
        if name.startswith("/") or "\\" in name or "\0" in name or ".." in steps:
            raise _refuse("a file in it has a name that leads out of it")
        if stat.S_ISLNK(entry.external_attr >> 16):
            raise _refuse("it holds a link")
        if entry.compress_type not in COMPRESSIONS:
            raise _refuse("it is packed in a way that Android does not know")
        if name in seen:
            raise _refuse("it holds two files of one name")
        seen.add(name)


def unpack(file: Path, into: Path, limit: int = UNPACKED) -> list[Path]:
    """The .apk files of a bundle, under names of our own (0.apk, 1.apk, ...)."""
    with open_zip(file) as zip_file:
        entries = zip_file.infolist()
        check_entries(entries)
        apks = [
            entry
            for entry in entries
            # bundletool keeps whole packages for old phones beside the splits.
            if entry.filename.endswith(".apk") and not entry.filename.startswith("standalones/")
        ]
        if not apks:
            raise _refuse("there is no app in it")
        if len(apks) > MOST_APKS:
            raise _refuse("it holds too many parts")
        left, files = limit, []
        for number, entry in enumerate(apks):
            files.append(into / f"{number}.apk")
            try:
                with zip_file.open(entry) as source, files[-1].open("xb") as target:
                    while piece := source.read(PIECE):
                        left -= len(piece)
                        if left < 0:
                            raise _refuse("it unpacks to more than an app may be")
                        target.write(piece)
            except DAMAGED:
                raise _refuse(BROKEN) from None
            except OSError as error:
                # A place in the file that there cannot be. Others are the disk's, and are told as such.
                if error.errno != errno.EINVAL:
                    raise
                raise _refuse(BROKEN) from None
    return files


def _config(split: str | None) -> str | None:
    """`x86_64` of `config.x86_64` or `feature.config.x86_64`; None for a base or a feature."""
    if split is None:
        return None
    head, mark, tail = split.rpartition("config.")
    return tail if mark and (not head or head.endswith(".")) else None


def choose(parts: list[Part], language: str, density: int = 320) -> list[int]:
    """Which parts to install: the base, the features, and of the settings' splits those for this computer:
    its processor, the nearest density, and the desktop's language with English beside it."""
    bases = [n for n, part in enumerate(parts) if part.split is None]
    if len(bases) != 1:
        raise _refuse("it has no base, or more than one")
    chosen, densities = [], {}
    wanted_languages = {language.split("-")[0].split("_")[0], "en"}
    for number, part in enumerate(parts):
        config = _config(part.split)
        if config is None:
            chosen.append(number)
        elif config in DENSITIES:
            owner = part.split.rpartition("config.")[0]
            densities.setdefault(owner, []).append((abs(DENSITIES[config] - density), number))
        elif config in ABIS:
            if config == "x86_64":
                chosen.append(number)
        elif LANGUAGE.fullmatch(config.split("_")[0]):
            if config.split("_")[0] in wanted_languages:
                chosen.append(number)
        else:
            chosen.append(number)
    chosen += [min(found)[1] for found in densities.values()]
    return sorted(chosen)
