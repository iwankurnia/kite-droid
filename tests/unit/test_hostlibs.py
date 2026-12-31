"""Finding the desktop's libraries, in systems made up here: folders with small files that look like
libraries. `kd test distros` tries real systems."""

import importlib.util
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("kd_hostlibs", ROOT / "host/kitedroid/hostlibs.py")
hostlibs = importlib.util.module_from_spec(spec)
sys.modules["kd_hostlibs"] = hostlibs
spec.loader.exec_module(hostlibs)


def library(needed: tuple[str, ...] = (), run_path: str = "", machine: int = 62) -> bytes:
    """The parts of an ELF file that say what it needs, loaded 0x1000 higher than they are in the file."""
    names = b"\0"
    entries = []
    for tag, text in [*((1, name) for name in needed), *([(29, run_path)] if run_path else [])]:
        entries.append((tag, len(names)))
        names += text.encode() + b"\0"
    dynamic_at = 64 + 2 * 56
    names_at = dynamic_at + 16 * (len(entries) + 3)
    entries += [(5, 0x1000 + names_at), (10, len(names)), (0, 0)]
    dynamic = b"".join(struct.pack("<QQ", *entry) for entry in entries)
    size = names_at + len(names)
    header = b"\x7fELF\x02\x01\x01".ljust(16, b"\0")
    header += struct.pack("<HHIQQQIHHHHHH", 3, machine, 1, 0, 64, 0, 0, 64, 56, 2, 0, 0, 0)
    load = struct.pack("<IIQQQQQQ", 1, 4, 0, 0x1000, 0x1000, size, size, 0x1000)
    table = struct.pack("<IIQQQQQQ", 2, 4, dynamic_at, 0x1000 + dynamic_at, 0, len(dynamic), len(dynamic), 8)
    return header + load + table + dynamic + names


def cache(entries: list[tuple[str, str, int, int]], before: bytes = b"") -> bytes:
    """/etc/ld.so.cache with these names, paths, kinds and processor levels."""
    texts, rows = b"", b""
    for name, path, kind, processors in entries:
        at = 48 + 24 * len(entries) + len(texts)
        rows += struct.pack("<iIIIQ", kind, at, at + len(name) + 1, 0, processors)
        texts += name.encode() + b"\0" + path.encode() + b"\0"
    head = b"glibc-ld.so.cache1.1" + struct.pack("<II", len(entries), len(texts))
    return before + head.ljust(48, b"\0") + rows + texts


class System:
    def __init__(self, root: Path) -> None:
        self.root = root

    def put(self, path: str, data: bytes | str) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data if isinstance(data, bytes) else data.encode())

    def link(self, path: str, target: str) -> None:
        place = self.root / path
        place.parent.mkdir(parents=True, exist_ok=True)
        place.symlink_to(target)

    def files(self) -> dict[str, str]:
        found = hostlibs.find(self.root)
        return {place: str(path.relative_to(self.root)) for place, path in found.files.items()}


@pytest.fixture
def system(tmp_path):
    """The least that apps can draw with."""
    made = System(tmp_path)
    made.put("usr/lib64/libc.so.6", library((hostlibs.LOADER,)))
    made.put(f"usr/lib64/{hostlibs.LOADER}", library())
    for name in ("libm.so.6", "libEGL.so.1", "libGLESv2.so.2"):
        made.put(f"usr/lib64/{name}", library(("libc.so.6",)))
    return made


def test_the_least_is_enough(system):
    found = hostlibs.find(system.root)
    assert hostlibs.problem(found) == ""
    assert set(found.files) == {f"lib/{name}" for name in (hostlibs.LOADER, *hostlibs.NEEDED)}


def test_what_a_library_needs_comes_along(system):
    system.put("usr/lib64/libEGL.so.1", library(("libone.so", "libgone.so")))
    system.put("usr/lib64/libone.so", library(("libtwo.so",)))
    system.put("usr/lib64/libtwo.so", library(("libone.so",)))  # in a circle
    assert {"lib/libone.so", "lib/libtwo.so"} <= set(system.files())
    assert "libgone.so" in hostlibs.find(system.root).missing


def test_a_library_can_say_where_its_own_are(system):
    system.put("usr/lib64/libEGL.so.1", library(("libown.so", "libother.so"), "$ORIGIN/driver:/opt/more"))
    system.put("usr/lib64/driver/libown.so", library())
    system.put("opt/more/libother.so", library())
    files = system.files()
    assert files["lib/libown.so"] == "usr/lib64/driver/libown.so"
    assert files["lib/libother.so"] == "opt/more/libother.so"


def test_links_stay_inside_the_system(system):
    system.put("usr/lib64/libEGL.so.1", library(("libreal.so", "libup.so")))
    system.link("usr/lib64/libreal.so", "/etc/alternatives/real")
    system.link("etc/alternatives/real", "/opt/libreal.so.1.2")
    system.link("usr/lib64/libup.so", "../../../../../../opt/libreal.so.1.2")
    system.put("opt/libreal.so.1.2", library())
    files = system.files()
    assert files["lib/libreal.so"] == files["lib/libup.so"] == "opt/libreal.so.1.2"


def test_a_link_in_a_circle_is_a_missing_library(system):
    system.put("usr/lib64/libEGL.so.1", library(("libloop.so",)))
    system.link("usr/lib64/libloop.so", "libloop.so")
    assert "libloop.so" in hostlibs.find(system.root).missing


def test_the_cache_knows_unusual_places(system):
    system.put("usr/lib64/libEGL.so.1", library(("libfar.so",)))
    system.put("opt/far/libfar.so", library())
    entries = [
        ("libfar.so", "/opt/far32/libfar.so", 0x0003, 0),  # for 32 bits
        ("libfar.so", "/opt/far/v3/libfar.so", 0x0303, 1 << 62),  # for newer processors
        ("libfar.so", "/opt/far/libfar.so", 0x0303, 0),
    ]
    system.put("etc/ld.so.cache", cache(entries, before=b"ld.so-1.7.0\0\0\0\0\0"))
    assert system.files()["lib/libfar.so"] == "opt/far/libfar.so"


def test_libraries_for_other_machines_are_passed_over(system):
    system.put("usr/lib/x86_64-linux-gnu/libEGL.so.1", library(machine=183))
    system.put("lib/x86_64-linux-gnu/libEGL.so.1", b"INPUT(libEGL.so)")  # a linker script
    assert system.files()["lib/libEGL.so.1"] == "usr/lib64/libEGL.so.1"


def test_glvnds_drivers_come_with_their_lists(system):
    system.put("usr/lib64/libEGL_mesa.so.0", library(("libgallium.so",)))
    system.put("usr/lib64/libgallium.so", library())
    system.put("usr/share/glvnd/egl_vendor.d/50_mesa.json", '{"ICD": {"library_path": "libEGL_mesa.so.0"}}')
    system.put("usr/share/glvnd/egl_vendor.d/10_gone.json", '{"ICD": {"library_path": "libEGL_gone.so.0"}}')
    system.put("usr/share/glvnd/egl_vendor.d/90_bad.json", "[]")
    files = system.files()
    assert {"egl_vendor.d/50_mesa.json", "lib/libEGL_mesa.so.0", "lib/libgallium.so"} <= set(files)
    # A list whose driver is not here would only make GLVND try in vain.
    assert not {"egl_vendor.d/10_gone.json", "egl_vendor.d/90_bad.json"} & set(files)


def test_drivers_and_modules_beside_the_libraries_come_too(system):
    system.put("usr/lib64/dri/iris_dri.so", library(("libdrm.so.2",)))
    system.put("usr/lib64/libdrm.so.2", library())
    system.put("usr/lib64/gbm/dri_gbm.so", library())
    system.put("usr/lib64/pipewire-0.3/libpipewire-module-client-node.so", library())
    system.put("usr/lib64/pipewire-0.3/libpipewire-module-raop-sink.so", library(("libssl.so.3",)))
    system.put("usr/lib64/spa-0.2/support/libspa-support.so", library())
    files = set(system.files())
    assert {"dri/iris_dri.so", "lib/libdrm.so.2", "gbm/dri_gbm.so"} <= files
    assert {"pipewire/libpipewire-module-client-node.so", "spa/support/libspa-support.so"} <= files
    assert "pipewire/libpipewire-module-raop-sink.so" not in files


def test_a_system_that_cannot_is_told_why(tmp_path):
    assert "musl" in hostlibs.problem(hostlibs.find(tmp_path))
    made = System(tmp_path)
    made.put("usr/lib64/libc.so.6", library((hostlibs.LOADER,)))
    made.put(f"usr/lib64/{hostlibs.LOADER}", library())
    said = hostlibs.problem(hostlibs.find(tmp_path))
    assert "libEGL.so.1" in said and "Mesa" in said


@pytest.mark.parametrize("data", [b"", b"\x7fELF\x02\x01", library()[:100], library(("libx.so",))[:-9]])
def test_a_broken_file_is_not_a_library(tmp_path, data):
    (tmp_path / "libx.so").write_bytes(data)
    with pytest.raises(hostlibs.NotALibrary):
        hostlibs.read_elf(tmp_path / "libx.so")
