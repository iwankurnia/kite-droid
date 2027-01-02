"""The door's cameras against an app that lies, and what closes them (M6.2, docs/camera.md). The app's end is
spoken to by hand here, so these need neither Android nor a graphics chip."""

import ctypes
import errno
import fcntl
import mmap
import os
import random
import shutil
import socket
import struct
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import Desk, in_container, wait_for
from gi.repository import GLib
from pictures import BARS, MadeUpCamera, yuv

pytestmark = pytest.mark.skipif(
    not (in_container() and shutil.which("sway")),
    reason="the desktop is in its own container: tools/kd test",
)
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "host"))
from kitedroid.door.camera import Camera

VIEW = ROOT / "build/bridge/libkd_view.so"
# bridge/view_shared.h
LOOK, OPEN, CLOSE, RETURN = 1, 2, 3, 4
CAMERA, LIST, OPENED, PICTURE, CLOSED = 1, 2, 3, 4, 5
HEAD = struct.Struct("<II10iqq")
NAMES = [
    "what",
    "stream",
    "error",
    "camera",
    "facing",
    "width",
    "height",
    "format",
    "full",
    "bt709",
    "place",
    "count",
    "size",
    "ns",
]
NV12 = 1
PLACES = 4
WAYS = (("nv12", 640, 480, 30), ("nv12", 320, 240, 30))


class Viewer:
    """An app's end of its cameras."""

    def __init__(self, may=lambda: True, label="Viewer"):
        self.heard: list[bool] = []
        self.door = Camera(VIEW, "org.kitedroid.viewer", label, may, self.heard.append)
        answer, file = self.door.connection()
        assert file is not None, answer
        self.socket = socket.socket(fileno=file)
        self.socket.settimeout(5)
        self.sizes: dict[int, list[tuple[int, int, int]]] = {}
        self.file = -1

    def say(self, what: int, stream: int = 0, *about: int) -> None:
        self.socket.send(struct.pack("<II4i", what, stream, *(about or (0, 0, 0, 0))))

    def hear(self) -> dict:
        said, files, _, _ = socket.recv_fds(self.socket, 4096, 1)
        assert said, "the helper has hung up"
        told = dict(zip(NAMES, HEAD.unpack_from(said), strict=True))
        if files:
            self.file = files[0]
        if told["what"] == CAMERA:
            modes = struct.iter_unpack("<3i", said[HEAD.size :][: 12 * told["count"]])
            self.sizes[told["camera"]] = list(modes)
        return told

    def wait(self, what: int, stream: int | None = None) -> dict:
        """The next word of this kind; pictures before it are given back."""
        while True:
            told = self.hear()
            if told["what"] == what and stream in (None, told["stream"]):
                return told
            if told["what"] == PICTURE:
                self.say(RETURN, told["stream"], told["place"], 0, 0, 0)

    def cameras(self, at_least: int = 1) -> dict:
        while self.wait(LIST)["count"] < at_least:
            self.sizes.clear()
        return self.sizes

    def open(self, stream=1, camera=0, width=640, height=480, rate=30) -> dict:
        self.say(OPEN, stream, camera, width, height, rate)
        return self.wait(OPENED, stream)

    def films(self, stream: int = 1) -> bool:
        """Do pictures still come? Five of them are looked at."""
        count = 0
        for _ in range(5):
            told = self.wait(PICTURE, stream)
            self.say(RETURN, stream, told["place"], 0, 0, 0)
            count += 1
        return count == 5


@pytest.fixture
def desk(monkeypatch):
    with Desk() as one:
        monkeypatch.setenv("XDG_RUNTIME_DIR", str(one.folder / "run"))
        yield one


def spin(seconds: float = 0.2) -> None:
    """The helper's main loop, which a test has to turn itself."""
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        GLib.MainContext.default().iteration(False)
        time.sleep(0.01)


def test_pictures_come_with_the_right_colours(desk):
    camera = MadeUpCamera(desk, WAYS)
    viewer = Viewer()
    assert viewer.cameras() == {0: [(640, 480, 30), (320, 240, 30)]}
    told = viewer.open(width=300, height=200)
    assert (told["error"], told["width"], told["height"], told["format"]) == (0, 320, 240, NV12), told
    assert told["count"] == PLACES
    memory = mmap.mmap(viewer.file, 0, prot=mmap.PROT_READ)
    seen = set()
    for _ in range(40):
        picture = viewer.wait(PICTURE)
        at = picture["place"] * told["size"]
        for number, colour in enumerate(BARS):
            y, u, v = yuv(colour)
            x = 40 * number + 20
            found = memory[at + 320 * 100 + x], *memory[at + 320 * (240 + 50) + x : at + 320 * 290 + x + 2]
            assert found == (y, u, v), (number, found)
        seen.add(memory[at])
        viewer.say(RETURN, 1, picture["place"], 0, 0, 0)
    assert seen == {30, 220}, "the pictures do not move"
    spin()
    assert viewer.heard == [True] and camera.films()
    viewer.say(CLOSE, 1)
    wait_for(lambda: not camera.films(), "the camera to be closed")
    spin()
    assert viewer.heard == [True, False]


def test_a_camera_comes_and_goes(desk):
    viewer = Viewer()
    assert viewer.cameras(0) == {}
    first = MadeUpCamera(desk, WAYS[:1])
    assert viewer.cameras() == {0: [(640, 480, 30)]}
    assert viewer.open()["error"] == 0 and viewer.films()
    second = MadeUpCamera(desk, WAYS[1:], name="another")
    assert len(viewer.cameras(2)) == 2
    first.unplug()
    assert viewer.wait(CLOSED, 1)["error"] == errno.ENODEV
    assert viewer.open(2, 0)["error"] == errno.ENODEV
    assert viewer.open(3, 1)["error"] == 0 and viewer.films(3)
    second.unplug()


def test_only_who_may_films(desk):
    camera = MadeUpCamera(desk, WAYS)
    allowed = [False]
    viewer = Viewer(lambda: allowed[0])
    viewer.cameras()
    assert viewer.open()["error"] == errno.EACCES
    allowed[0] = True
    viewer.door.look()
    assert viewer.open()["error"] == 0 and viewer.films()
    # The person takes it back: it is closed before the helper goes on.
    allowed[0] = False
    viewer.door.look()
    assert viewer.wait(CLOSED)["error"] == errno.EACCES
    wait_for(lambda: not camera.films(), "the camera to be closed")
    assert viewer.open()["error"] == errno.EACCES
    allowed[0] = True
    viewer.door.look()
    assert viewer.open()["error"] == 0 and viewer.films()
    # Nobody sees the app.
    viewer.door.show(False)
    assert viewer.wait(CLOSED)["error"] == errno.EACCES
    viewer.door.show(True)
    assert viewer.open()["error"] == 0 and viewer.films()
    spin()
    assert viewer.heard == [True]
    # It has ended, and something of it still holds the socket.
    viewer.door.close()
    wait_for(lambda: not camera.films(), "the camera to be closed")
    assert viewer.heard[-1] is False
    with pytest.raises((OSError, AssertionError)):
        viewer.wait(LIST)
        viewer.say(LOOK)
        viewer.wait(LIST)


def test_who_looks_away_does_not_film(desk):
    """An app that stands still, or keeps the pictures: nobody tells the helper of it."""
    camera = MadeUpCamera(desk, WAYS)
    viewer = Viewer()
    viewer.cameras()
    viewer.open()
    wait_for(camera.films, "the camera to film")
    began = time.monotonic()
    wait_for(lambda: not camera.films(), "the camera to be closed")
    assert time.monotonic() - began < 1.5
    places = [viewer.hear() for _ in range(PLACES + 1)]
    assert [one["what"] for one in places] == [PICTURE] * PLACES + [CLOSED]
    assert places[-1]["error"] == errno.ETIME


def test_lies_harm_nobody(desk):
    MadeUpCamera(desk, WAYS)
    call, hostile = Viewer(label="Call"), Viewer(label="Hostile")
    call.cameras()
    hostile.cameras()
    assert call.open()["error"] == 0
    assert hostile.open()["error"] == 0
    # Its memory is for reading, and stays as long as it is.
    for spoil in (
        lambda: os.ftruncate(hostile.file, 0),
        lambda: mmap.mmap(hostile.file, 0),
        lambda: os.pwrite(hostile.file, b"x", 0),
        lambda: fcntl.fcntl(hostile.file, fcntl.F_ADD_SEALS, fcntl.F_SEAL_WRITE),
    ):
        with pytest.raises(PermissionError):
            spoil()
    # Nor can it be had for writing by another name.
    with pytest.raises(PermissionError):
        mmap.mmap(os.open(f"/proc/self/fd/{hostile.file}", os.O_RDWR), 0)
    chance = random.Random(6)
    lies = [0, 1, -1, 2**31 - 1, -(2**31), 7, 64]
    for _ in range(400):
        what, stream = chance.choice((RETURN, RETURN, CLOSE, 99, 2**32 - 1)), chance.choice((0, 2, 2**32 - 1))
        hostile.say(what, stream, *(chance.choice(lies) for _ in range(4)))
        hostile.say(RETURN, 1, chance.choice(lies), 0, 0, 0)
    assert call.films()
    hostile.socket.send(b"x")
    with pytest.raises((OSError, AssertionError)):
        while True:
            hostile.hear()
    assert call.films()


def test_what_cannot_be_is_refused(desk):
    MadeUpCamera(desk, WAYS)
    viewer = Viewer()
    viewer.cameras()
    most = 2**31 - 1
    for about, error in (
        ({"width": 0}, errno.EINVAL),
        ({"width": most}, errno.EINVAL),
        ({"height": -1}, errno.EINVAL),
        ({"rate": 0}, errno.EINVAL),
        ({"stream": 0}, errno.EINVAL),
        ({"camera": -1}, errno.ENODEV),
        ({"camera": 5}, errno.ENODEV),
        ({"camera": most}, errno.ENODEV),
    ):
        assert viewer.open(**about)["error"] == error, about
        time.sleep(0.15)
    # A new second: an app may only open so many in one.
    time.sleep(1)
    for number in range(1, 4):
        assert viewer.open(number)["error"] == 0
        time.sleep(0.15)
    assert viewer.open(4)["error"] == errno.EMFILE
    assert viewer.open(3)["error"] in (errno.EMFILE, errno.EINVAL)
    viewer.say(CLOSE, 2)
    assert viewer.open(3)["error"] == errno.EINVAL, "the same number twice"
    time.sleep(1)
    assert viewer.open(2)["error"] == 0
    # More than some in a second.
    errors = []
    for _ in range(20):
        viewer.say(CLOSE, 2)
        errors.append(viewer.open(2)["error"])
    assert errno.EAGAIN in errors
    assert [viewer.door.connection()[1] is None for _ in range(4)] == [False, False, False, True]


def test_a_flood_does_not_stop_the_others(desk):
    camera = MadeUpCamera(desk, WAYS)
    call, hostile = Viewer(label="Call"), Viewer(label="Hostile")
    call.cameras()
    assert call.open()["error"] == 0
    hostile.socket.setblocking(False)
    until = time.monotonic() + 2
    # It asks, and reads no answer.
    while time.monotonic() < until:
        try:
            for what in (LOOK, OPEN, CLOSE):
                hostile.say(what, 9, 0, 640, 480, 30)
        except BlockingIOError:
            time.sleep(0.001)
        except OSError:
            break
    assert call.films()
    hostile.socket.close()
    call.say(CLOSE, 1)
    wait_for(lambda: not camera.films(), "the camera to be closed")


def test_pipewire_starts_again(desk):
    MadeUpCamera(desk, WAYS)
    viewer = Viewer()
    viewer.cameras()
    assert viewer.open()["error"] == 0 and viewer.films()
    desk.programs.started[desk.programs.named["pipewire"]].kill()
    assert viewer.wait(CLOSED)["error"] == errno.ENODEV
    assert viewer.wait(LIST)["count"] == 0
    for name in ("pipewire-0", "pipewire-0.lock"):
        (desk.folder / "run" / name).unlink(missing_ok=True)
    desk.start(["pipewire"], name="pipewire-again")
    wait_for((desk.folder / "run/pipewire-0").exists, "PipeWire")
    desk.start(["wireplumber"], name="wireplumber-again")
    MadeUpCamera(desk, WAYS, name="again")
    viewer.say(LOOK)
    viewer.cameras()
    assert viewer.open(2)["error"] == 0 and viewer.films(2)


def test_what_an_app_loads_knows_no_pipewire():
    assert ctypes.sizeof(ctypes.c_void_p) == 8
    library = ROOT / "build/bridge/libkd_media.so"
    assert b"libpipewire" not in library.read_bytes()
