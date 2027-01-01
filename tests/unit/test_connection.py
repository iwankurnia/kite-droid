"""Bad input closes the connection and leaves no file open. Needs GLib, which the build container has."""

import array
import contextlib
import json
import os
import socket
import sys
import threading
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="no PyGObject here: tools/kd test")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "host"))
from gi.repository import GLib
from kitedroid import messages
from kitedroid.connection import Connection
from kitedroid.messages import BadMessage
from test_messages import AB24, memfd

GOOD_SHM = {"ev": "shm", "layer": 1, "buf": 0, "w": 4, "h": 2, "fourcc": AB24, "stride": 16}
PLANE = {"offset": 0, "stride": 16}
BUFFER = {
    "ev": "buffer",
    "layer": 1,
    "buf": 0,
    "w": 4,
    "h": 2,
    "fourcc": AB24,
    "modifier": 0,
    "planes": [PLANE],
}
LAYER = {"layer": 1, "buf": 0, "x": 0, "y": 0, "w": 4, "h": 2, "dim": 0}
PRESENT = {"ev": "present", "layers": [LAYER], "seq": 1}


def line(about) -> bytes:
    return (json.dumps(about).encode() if not isinstance(about, bytes) else about) + b"\n"


# Each: what is sent, and how many files of which kind beside it.
BAD = {
    "not json": (b"{nonsense", []),
    "not utf-8": (b'{"ev":"\xff"}', []),
    "a list": (b"[1]", []),
    "too deep": (b"[" * 30000, []),
    "too long": (b'"' + b"x" * 70000 + b'"', []),
    "neither": ({"x": 1}, []),
    "do not a text": ({"id": 1, "do": 5}, []),
    "no id": ({"do": "hello", "version": 1}, []),
    "id negative": ({"id": -1, "do": "hello", "version": 1}, []),
    "version zero": ({"id": 1, "do": "hello", "version": 0}, []),
    "ev not a text": ({"ev": 1}, []),
    "shm without file": (GOOD_SHM, []),
    "shm two files": (GOOD_SHM, ["sealed", "sealed"]),
    "shm unsealed": (GOOD_SHM, ["loose"]),
    "shm small": ({**GOOD_SHM, "h": 9}, ["sealed"]),
    # More than the desktop could map, though nothing of it is ever written.
    "shm enormous": (GOOD_SHM, ["enormous"]),
    "shm not memfd": (GOOD_SHM, ["pipe"]),
    "shm stride": ({**GOOD_SHM, "stride": 15}, ["sealed"]),
    "width zero": ({**GOOD_SHM, "w": 0}, ["sealed"]),
    "width huge": ({**GOOD_SHM, "w": 9000}, ["sealed"]),
    "width a float": ({**GOOD_SHM, "w": 4.0}, ["sealed"]),
    "width a bool": ({**GOOD_SHM, "w": True}, ["sealed"]),
    "fourcc": ({**GOOD_SHM, "fourcc": 1}, ["sealed"]),
    "no planes": ({**BUFFER, "planes": []}, []),
    "five planes": ({**BUFFER, "planes": [PLANE] * 5}, ["sealed"] * 5),
    "plane outside": ({**BUFFER, "h": 3}, ["sealed"]),
    "plane offset": ({**BUFFER, "planes": [{"offset": 99, "stride": 16}]}, ["sealed"]),
    "modifier": ({**BUFFER, "modifier": -1}, ["sealed"]),
    "plane of a pipe": (BUFFER, ["pipe"]),
    "fences not a number": ({**PRESENT, "fences": True}, ["sealed"]),
    "fence missing": ({**PRESENT, "fences": 1}, []),
    "dim": ({**PRESENT, "layers": [{**LAYER, "dim": 256}]}, []),
    "place": ({**PRESENT, "layers": [{**LAYER, "x": 100000}]}, []),
    "layer twice": ({**PRESENT, "layers": [LAYER, LAYER]}, []),
    "layers not a list": ({**PRESENT, "layers": 3}, []),
    "a file for nothing": ({"ev": "unbuffer", "layer": 1, "buf": 0}, ["sealed"]),
    "seventeen files": (GOOD_SHM, ["sealed"] * 17),
    "title not a text": ({"ev": "title", "text": 5}, []),
    "title too long": ({"ev": "title", "text": "x" * 257}, []),
    "title of two lines": ({"ev": "title", "text": "a\nb"}, []),
    "title colour": ({"ev": "title", "text": "a", "colour": 1 << 24}, []),
    "cursor unknown": ({"ev": "cursor", "name": "url(x)"}, []),
    "cursor not a text": ({"ev": "cursor", "name": ["text"]}, []),
    "field on not a bool": ({"ev": "text-input", "on": 1}, []),
    "field kind": ({"ev": "text-input", "on": True, "x": 0, "y": 0, "h": 1, "kind": "secret"}, []),
    "field kind not a text": ({"ev": "text-input", "on": True, "x": 0, "y": 0, "h": 1, "kind": []}, []),
    "field place": ({"ev": "text-input", "on": True, "x": 1 << 20, "y": 0, "h": 1, "kind": "text"}, []),
    "field height": ({"ev": "text-input", "on": True, "x": 0, "y": 0, "h": 0, "kind": "text"}, []),
}


def make(kind: str) -> list[int]:
    if kind == "pipe":
        reading, writing = os.pipe()
        os.close(writing)
        return reading
    if kind == "enormous":
        return memfd(1 << 44, seal=True)
    return memfd(32, seal=kind == "sealed")


def open_files() -> int:
    return len(os.listdir("/proc/self/fd"))


def talk(data: bytes, kinds: list[str], handle=lambda message: message.close()) -> list[str]:
    """Sends to a connection and gives what it said when it closed, if it did."""
    ours, theirs = socket.socketpair()
    why: list[str] = []
    connection = Connection(ours, handle, why.append)
    handles = [make(kind) for kind in kinds]
    rights = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", handles))] if handles else []
    theirs.sendmsg([data], rights)
    for file in handles:
        os.close(file)
    context = GLib.MainContext.default()
    for _ in range(200):
        if not context.iteration(False) and (why or not data):
            break
    theirs.close()
    for _ in range(50):
        context.iteration(False)
    connection.close("the test is over")
    return why


@pytest.fixture(scope="module", autouse=True)
def the_loop_has_its_own_files():
    """GLib opens its wake-up file at first use; that one stays."""
    talk(b"x\n", [])


def test_there_are_thirty_bad_ones():
    assert len(BAD) >= 30


@pytest.mark.parametrize("name", BAD)
def test_a_bad_message_closes_and_leaves_no_file(name):
    about, kinds = BAD[name]
    before = open_files()
    why = talk(line(about), kinds)
    assert why and why[0] != "the app closed it", name
    assert open_files() == before


def test_what_the_handler_refuses_is_closed_too():
    def refuse(message):
        raise BadMessage("no")

    before = open_files()
    assert talk(line(GOOD_SHM), ["sealed"], refuse) == ["no"]
    assert open_files() == before


def test_a_fault_of_our_own_closes_that_app_and_leaves_no_file():
    def fail(message):
        raise ValueError("a fault")

    before = open_files()
    why = talk(line(GOOD_SHM), ["sealed"], fail)
    assert len(why) == 1 and "a fault" in why[0]
    assert open_files() == before


def test_good_messages_keep_it_open():
    got = []
    before = open_files()

    def take(message):
        got.append(type(message).__name__)
        message.close()

    why = talk(
        line({"id": 1, "do": "hello", "version": 1}) + line({"ev": "not-yet-known"}) + line(GOOD_SHM),
        ["sealed"],
        take,
    )
    assert got == ["Hello", "Shm"] and why == ["the app closed it"]
    assert open_files() == before and messages.FILES_AT_MOST == 16


def test_an_app_that_never_stops_talking_leaves_time_to_draw():
    ours, theirs = socket.socketpair()
    heard, drawn = [], []
    connection = Connection(ours, heard.append, lambda why: None)
    stop = threading.Event()

    def talk():
        with contextlib.suppress(OSError):
            while not stop.is_set():
                theirs.sendall(line({"id": 1, "do": "something"}) * 500)

    talking = threading.Thread(target=talk)
    talking.start()
    loop = GLib.MainLoop()
    # As GTK draws: behind events (GDK_PRIORITY_REDRAW).
    GLib.timeout_add(10, lambda: drawn.append(1) or True, priority=GLib.PRIORITY_HIGH_IDLE + 20)
    GLib.timeout_add(1000, loop.quit, priority=GLib.PRIORITY_HIGH)
    loop.run()
    stop.set()
    connection.close("enough")
    theirs.close()
    talking.join()
    # Of 100 that are due; with the app read first there is next to none, on a busy computer too.
    assert heard and len(drawn) > 20


def test_a_socket_goes_with_its_own_message_even_behind_others():
    ours, theirs = socket.socketpair()
    theirs.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
    connection = Connection(theirs, lambda message: None, lambda why: None)
    one, other = socket.socketpair()
    # More than the kernel takes at once, so that the message with the socket waits its turn.
    connection.send({"id": 1, "text": "x" * 100_000})
    connection.send({"id": 2, "file": True}, one)
    connection.send({"id": 3})
    ours.setblocking(False)
    got, files, first_with_file = b"", [], None
    while b'"id": 3' not in got and b'"id":3' not in got:
        GLib.MainContext.default().iteration(False)
        try:
            piece, data, _, _ = ours.recvmsg(1000, socket.CMSG_SPACE(64))
        except BlockingIOError:
            continue
        if data:
            first_with_file = len(got)
            files += array.array("i", data[0][2])
        got += piece
    assert len(files) == 1 and got.index(b"\n") + 1 == first_with_file
    with socket.socket(fileno=files[0]) as passed:
        passed.send(b"through")
        assert other.recv(7) == b"through"
    other.close()
    ours.close()
