"""Ways out of a picked folder. Each is first walked with a plain `open`, where it has to lead out: a way that
never works, for whatever other reason, would look like a protection."""

import errno
import os
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "host"))
from kitedroid.door import beneath
from kitedroid.paths import Problem

SECRET = b"secret"


@pytest.fixture
def tree(tmp_path):
    """`picked` is the folder the person chose; `outside/secret` is what must not be reached through it."""
    picked, outside = tmp_path / "picked", tmp_path / "outside"
    for folder in (picked / "sub/deep", outside):
        folder.mkdir(parents=True)
    (outside / "secret").write_bytes(SECRET)
    (picked / "sub/file").write_bytes(b"ours")
    links = {
        "relative": "../outside/secret",
        "absolute": str(outside / "secret"),
        "folder": "../outside",
        "absolute-folder": str(outside),
        "parent": "..",
        "root": "/",
        "to-link": "relative",
        "to-folder-link": "folder",
        "sub/deeper": "../../outside/secret",
    }
    for name, target in links.items():
        (picked / name).symlink_to(target)
    held = os.open(outside / "secret", os.O_RDONLY)
    (picked / "to-proc").symlink_to(f"/proc/self/fd/{held}")
    (picked / "proc").symlink_to("/proc/self")
    top = os.open(picked, os.O_PATH | os.O_DIRECTORY)
    yield top, outside, held
    os.close(top)
    os.close(held)


WAYS = [
    "../outside/secret",
    "sub/../../outside/secret",
    "sub/deep/../../../outside/secret",
    "{outside}/secret",
    "relative",
    "absolute",
    "folder/secret",
    "absolute-folder/secret",
    "parent/outside/secret",
    "root{outside}/secret",
    "to-link",
    "to-folder-link/secret",
    "sub/deeper",
    "to-proc",
    "proc/root{outside}/secret",
    "proc/fd/{held}",
]


def read(handle: int) -> bytes:
    try:
        return os.read(handle, 100)
    finally:
        os.close(handle)


def test_there_are_fifteen_ways():
    assert len(WAYS) >= 15


@pytest.mark.parametrize("way", WAYS)
def test_a_way_out_is_refused(tree, way):
    top, outside, held = tree
    way = way.format(outside=outside, held=held)
    os.lseek(held, 0, os.SEEK_SET)
    assert read(os.open(way, os.O_RDONLY, dir_fd=top)) == SECRET, "the way leads nowhere: this test is empty"
    with pytest.raises(OSError) as refused:
        os.close(beneath.below(top, way, os.O_RDONLY))
    assert refused.value.errno in (errno.EXDEV, errno.ELOOP)


def test_a_magic_link_is_refused_below_proc_itself():
    handle = os.open("/dev/null", os.O_RDONLY)
    top = os.open("/proc/self/fd", os.O_PATH | os.O_DIRECTORY)
    try:
        os.close(os.open(str(handle), os.O_RDONLY, dir_fd=top))
        with pytest.raises(OSError) as refused:
            beneath.below(top, str(handle), os.O_RDONLY)
        assert refused.value.errno == errno.ELOOP
    finally:
        os.close(top)
        os.close(handle)


def test_what_stays_inside_opens(tree):
    top, *_ = tree
    (Path(f"/proc/self/fd/{top}") / "near").symlink_to("sub/file")
    for way in ("sub/file", "sub/deep/../file", "near"):
        assert read(beneath.below(top, way, os.O_RDONLY)) == b"ours"


def test_a_link_put_on_the_way_to_what_was_picked_is_refused(tree, tmp_path):
    _, outside, _ = tree
    picked = tmp_path / "picked/sub/file"
    assert read(beneath.exactly(str(picked), os.O_RDONLY)) == b"ours"
    (tmp_path / "picked/sub").rename(tmp_path / "moved")
    (tmp_path / "picked/sub").symlink_to(outside)
    (outside / "file").write_bytes(SECRET)
    assert picked.read_bytes() == SECRET
    with pytest.raises(OSError) as refused:
        beneath.exactly(str(picked), os.O_RDONLY)
    assert refused.value.errno == errno.ELOOP


def test_a_folder_swapped_for_a_link_while_it_is_opened(tree, tmp_path):
    """Another thread swaps `sub` and a link to outside without pause."""
    top, outside, _ = tree
    (outside / "file").write_bytes(SECRET)
    (tmp_path / "picked/other").symlink_to(outside)
    stop = threading.Event()

    def swap():
        while not stop.is_set():
            # RENAME_EXCHANGE: both names are there at every moment.
            beneath._libc.renameat2(top, b"sub", top, b"other", 2)

    thread = threading.Thread(target=swap)
    thread.start()
    plain, safe = set(), set()
    try:
        for _ in range(100_000):
            try:
                plain.add(read(os.open("sub/file", os.O_RDONLY, dir_fd=top)))
            except OSError:
                pass
            try:
                safe.add(read(beneath.below(top, "sub/file", os.O_RDONLY)))
            except OSError:
                pass
            if {SECRET, b"ours"} <= plain and b"ours" in safe and len(safe) + len(plain) > 2:
                break
        for _ in range(3000):
            try:
                safe.add(read(beneath.below(top, "sub/file", os.O_RDONLY)))
            except OSError:
                pass
    finally:
        stop.set()
        thread.join()
    assert SECRET in plain, "the swapping never led a plain open outside"
    assert safe == {b"ours"}


def test_renaming_never_goes_over_what_is_there(tmp_path):
    (tmp_path / "a").write_bytes(b"a")
    (tmp_path / "b").write_bytes(b"b")
    folder = os.open(tmp_path, os.O_RDONLY)
    try:
        with pytest.raises(FileExistsError):
            beneath.rename_new(folder, "a", "b")
        beneath.rename_new(folder, "a", "c")
    finally:
        os.close(folder)
    assert (tmp_path / "b").read_bytes() == b"b" and (tmp_path / "c").read_bytes() == b"a"


def test_without_openat2_nothing_is_opened(tmp_path, monkeypatch):
    monkeypatch.setattr(beneath, "_OPENAT2", 100_000)  # a number that no kernel has
    with pytest.raises(Problem, match="openat2"):
        beneath.exactly(str(tmp_path), os.O_RDONLY)
