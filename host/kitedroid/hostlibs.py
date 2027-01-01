#!/usr/bin/env python3
"""Finds the desktop's own graphics, video and sound libraries, with everything they need, for an app's box.

The app gets these files under /host and nothing else of the desktop (docs/bridge.md). They are found by
reading the files themselves and the linker's cache. Never by `ldd`: it runs what it looks at.

By hand: `hostlibs.py [--root FOLDER]` prints each file and its place under /host.
"""

import argparse
import json
import struct
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

LOADER = "ld-linux-x86-64.so.2"
# What our side opens by name. The first ones an app cannot draw without.
NEEDED = ("libc.so.6", "libm.so.6", "libEGL.so.1", "libGLESv2.so.2")
# libgcc_s: glibc opens it by itself when a thread ends early.
WELCOME = (
    "libGLESv1_CM.so.1",
    "libgbm.so.1",
    "libva.so.2",
    "libva-drm.so.2",
    "libpipewire-0.3.so.0",
    "libgcc_s.so.1",
)
# Where the linker looks when its cache does not know: the usual places of all distributions.
USUAL = ("usr/lib/x86_64-linux-gnu", "lib/x86_64-linux-gnu", "usr/lib64", "lib64", "usr/lib", "lib")
# GLVND's lists of EGL drivers; the first folder wins where both have a name.
VENDORS = ("etc/glvnd/egl_vendor.d", "usr/share/glvnd/egl_vendor.d")
# Folders beside the libraries whose files are opened by path: name, which files, place under /host.
PLUGINS = (
    ("gbm", "*_gbm.so", "gbm"),
    ("dri", "*_dri.so", "dri"),
    ("dri", "*_drv_video.so", "dri"),
    ("pipewire-0.3", "libpipewire-module-*.so", "pipewire"),
    ("spa-0.2", "support/libspa-*.so", "spa"),
    ("spa-0.2", "audioconvert/libspa-*.so", "spa"),
    ("spa-0.2", "videoconvert/libspa-*.so", "spa"),
)
# Of PipeWire's many modules, those a client uses; the rest are for its server and bring libraries along.
CLIENT_MODULES = (
    "adapter",
    "client-device",
    "client-node",
    "metadata",
    "protocol-native",
    "rt",
    "session-manager",
)
# Config files that a library reads by name, and where the desktop keeps them: place under /host, name,
# folders in the order they count.
CONFIGS = (("pipewire", "client.conf", ("etc/pipewire", "usr/share/pipewire")),)
MAX_LINKS = 40


class NotALibrary(Exception):
    """Not a file for 64-bit x86 that can be read."""


@dataclass(frozen=True)
class Elf:
    needed: tuple[str, ...]
    run_path: tuple[str, ...]
    name: str = ""


@dataclass
class HostLibraries:
    # The place under /host, and the file.
    files: dict[str, Path] = field(default_factory=dict)
    # Libraries that some file asks for and that are not here.
    missing: set[str] = field(default_factory=set)


def read_elf(path: Path) -> Elf:
    """What a library says it needs."""
    try:
        with path.open("rb") as file:
            return _read_elf(file)
    except (OSError, struct.error, UnicodeDecodeError, ValueError) as error:
        raise NotALibrary(f"{path}: {error}") from error


def _read_elf(file) -> Elf:
    header = file.read(64)
    if header[:6] != b"\x7fELF\x02\x01" or struct.unpack_from("<H", header, 18)[0] != 62:
        raise ValueError("not an ELF file for x86-64")
    offset, size, count = struct.unpack_from("<Q", header, 32)[0], *struct.unpack_from("<HH", header, 54)
    file.seek(offset)
    parts = [struct.unpack("<IIQQQQQQ", file.read(size)[:56]) for _ in range(count)]
    dynamic = next((part for part in parts if part[0] == 2), None)
    if dynamic is None:
        return Elf((), ())
    file.seek(dynamic[2])
    table = file.read(dynamic[5])
    entries = []
    for tag, value in struct.iter_unpack("<QQ", table[: len(table) // 16 * 16]):
        if tag == 0:
            break
        entries.append((tag, value))
    values = dict(entries)
    if 5 not in values:
        return Elf((), ())
    # The table of names is given by its address in memory: look which part of the file goes there.
    names_at, names_size = values[5], values[10]
    start = next(p[2] + names_at - p[3] for p in parts if p[0] == 1 and p[3] <= names_at < p[3] + p[5])
    file.seek(start)
    names = file.read(names_size)

    def text(at: int) -> str:
        return names[at : names.index(b"\0", at)].decode()

    # DT_RUNPATH counts instead of DT_RPATH where there are both.
    run_path = text(values.get(29, values.get(15, -1))) if values.keys() & {15, 29} else ""
    return Elf(
        tuple(text(value) for tag, value in entries if tag == 1),
        tuple(folder for folder in run_path.split(":") if folder),
        text(values[14]) if 14 in values else "",
    )


def read_cache(data: bytes) -> dict[str, str]:
    """The linker's cache, /etc/ld.so.cache: each 64-bit library's name and path."""
    # Old systems have a table for an older linker before the one that counts.
    start = data.find(b"glibc-ld.so.cache1.1")
    if start < 0:
        return {}
    data = data[start:]
    count = struct.unpack_from("<I", data, 20)[0]
    found: dict[str, str] = {}
    for at in range(48, 48 + count * 24, 24):
        flags, name, path, _, processors = struct.unpack_from("<iIIIQ", data, at)
        # 0x0303: glibc, x86-64. Copies for newer processors are left out: the plain one runs everywhere.
        if flags == 0x0303 and not processors:
            key = data[name : data.index(b"\0", name)].decode()
            found.setdefault(key, data[path : data.index(b"\0", path)].decode())
    return found


class Finder:
    """Looks in one system, which may be another one than ours: links are followed inside `root`."""

    def __init__(self, root: Path = Path("/")) -> None:
        self.root = root
        self.found = HostLibraries()
        cache = self.inside("/etc/ld.so.cache")
        self.cache = read_cache(cache.read_bytes()) if cache.is_file() else {}

    def inside(self, path: str | Path) -> Path:
        """The real file behind a path of that system."""
        waiting = [part for part in reversed(Path(path).parts) if part != "/"]
        real: list[str] = []
        links = 0
        while waiting:
            part = waiting.pop()
            if part == "..":
                real = real[:-1]
                continue
            here = self.root.joinpath(*real, part)
            if here.is_symlink() and links < MAX_LINKS:
                links += 1
                target = here.readlink()
                if target.is_absolute():
                    real = []
                waiting += [step for step in reversed(target.parts) if step != "/"]
                continue
            real.append(part)
        return self.root.joinpath(*real)

    def library(self, name: str, folders: Iterable[str] = ()) -> Path | None:
        """The file that the linker would take for a name."""
        if "/" in name:
            places = [name]
        else:
            known = [self.cache[name]] if name in self.cache else []
            places = [*(f"{folder}/{name}" for folder in folders), *known, *(f"{f}/{name}" for f in USUAL)]
        for place in places:
            path = self.inside(place)
            if path.is_file():
                try:
                    read_elf(path)
                except NotALibrary:
                    continue  # one for 32 bits, say
                return path
        return None

    def add(self, name: str, folders: Iterable[str] = ()) -> bool:
        """A library and all it needs, under the name it is asked for by."""
        place = f"lib/{Path(name).name}"
        if place in self.found.files:
            return True
        path = self.library(name, folders)
        if path is None:
            self.found.missing.add(name)
            return False
        self.found.files[place] = path
        self.add_needs(path)
        return True

    def add_needs(self, path: Path) -> None:
        elf = read_elf(path)
        origin = "/" + str(path.parent.relative_to(self.root))
        folders = [f.replace("${ORIGIN}", origin).replace("$ORIGIN", origin) for f in elf.run_path]
        for name in elf.needed:
            self.add(name, folders)

    def add_vendors(self) -> None:
        """The EGL drivers that GLVND, which stands before them on most systems, chooses from."""
        for folder in VENDORS:
            for list_file in sorted(self.inside(folder).glob("*.json")):
                place = f"egl_vendor.d/{list_file.name}"
                if place in self.found.files:
                    continue
                path = self.inside(Path("/", folder, list_file.name))
                try:
                    library = json.loads(path.read_text())["ICD"]["library_path"]
                except (OSError, ValueError, KeyError, TypeError):
                    continue  # GLVND passes over it too
                if self.add(library):
                    self.found.files[place] = path

    def beside(self) -> Iterator[Path]:
        """The folders that the libraries found so far are in."""
        yield from dict.fromkeys(path.parent for path in list(self.found.files.values()))

    def add_plugins(self) -> None:
        for name, pattern, place in PLUGINS:
            for folder in self.beside():
                for path in sorted((folder / name).glob(pattern)):
                    module = path.stem.removeprefix("libpipewire-module-")
                    if name == "pipewire-0.3" and module not in CLIENT_MODULES:
                        continue
                    real = self.inside(Path("/") / path.relative_to(self.root))
                    target = f"{place}/{path.relative_to(folder / name)}"
                    if target in self.found.files or not real.is_file():
                        continue
                    self.found.files[target] = real
                    self.add_needs(real)

    def add_configs(self) -> None:
        """The config files the libraries read by name: PipeWire's client.conf, without which no client
        starts."""
        for place, name, folders in CONFIGS:
            for folder in folders:
                path = self.inside(Path("/", folder, name))
                if path.is_file():
                    self.found.files[f"{place}/{name}"] = path
                    break

    def everything(self) -> HostLibraries:
        for name in (LOADER, *NEEDED, *WELCOME):
            self.add(name)
        self.add_vendors()
        self.add_plugins()
        self.add_configs()
        return self.found


def find(root: Path = Path("/")) -> HostLibraries:
    return Finder(root).everything()


def problem(found: HostLibraries) -> str:
    """Why no app could draw with these, or nothing."""
    lost = [name for name in (LOADER, *NEEDED) if name in found.missing]
    if not lost:
        return ""
    if LOADER in lost or "libc.so.6" in lost:
        return "This system has no glibc for 64-bit x86, which kite-droid needs. Those with musl have none."
    return f"{', '.join(lost)}: not found. Install Mesa's EGL and OpenGL ES libraries."


def main(words: list[str]) -> int:
    parser = argparse.ArgumentParser(description="The desktop's libraries that an app is shown under /host.")
    parser.add_argument("--root", type=Path, default=Path("/"), help="look in the system in this folder")
    found = find(parser.parse_args(words).root)
    for place, path in sorted(found.files.items()):
        print(f"{place}\t{path}")
    if found.missing:
        print(f"hostlibs: not here: {', '.join(sorted(found.missing))}", file=sys.stderr)
    if said := problem(found):
        print(f"hostlibs: {said}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
