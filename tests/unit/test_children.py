"""An app's second processes: what their box holds, and how many and how often one app gets them."""

import socket
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="no PyGObject here: tools/kd test")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "host"))
from kitedroid import box, children
from kitedroid.paths import Problem

PARTS = {name: Path(f"/{name}") for name in ("system", "apex", "prepared", "jar", "libraries", "web")}


def app_box() -> box.Box:
    return box.Box(
        "org.example",
        **PARTS,
        package={"base.apk": Path("/package")},
        data=Path("/data"),
        desktop={"lib.so": Path("/lib.so")},
        link=Path("/link"),
        chip=box.Chip(Path("/dev/dri/renderD128"), "226:128", "pci", {}),
        network=True,
        certificates=Path("/certificates"),
        settings={"KD_NETWORK": "{}"},
    )


def test_nothing_of_the_apps_box_but_android_is_taken_over():
    made = children.describe(app_box())
    # Every part of a box is either Android's, or empty: a new one has to be decided on here.
    empty = box.Box("org.example", **PARTS, package={}, data=None, limits=children.LIMITS)
    assert made == empty


class Running:
    def __init__(self, *words, **more):
        self.process = subprocess.Popen(["sleep", "60"])
        self.log, self.other = socket.socketpair(type=socket.SOCK_DGRAM)

    def kill(self):
        self.process.kill()

    def close(self):
        self.log.close()
        self.other.close()


@pytest.fixture
def made(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(children.box, "start", Running)
    monkeypatch.setattr(children.time, "monotonic", lambda: now[0])
    kids = children.Children(app_box(), lambda piece: None, lambda datagram: None)
    yield kids, now
    kids.close()


def test_an_app_has_only_so_many_at_once_and_in_a_minute(made):
    kids, now = made
    ends = [kids.start() for _ in range(children.AT_MOST)]
    with pytest.raises(Problem, match="at a time"):
        kids.start()
    kids.close()
    assert not kids.running
    for _ in range(children.STARTS - children.AT_MOST):
        ends.append(kids.start())
        kids.close()
    with pytest.raises(Problem, match="too often"):
        kids.start()
    now[0] += children.WITHIN_SECONDS + 1
    ends.append(kids.start())
    for end in ends:
        end.close()


def test_without_a_web_view_there_is_none():
    bare = box.Box("org.example", **{**PARTS, "web": None}, package={}, data=None)
    kids = children.Children(bare, lambda piece: None, lambda datagram: None)
    with pytest.raises(Problem, match="no web view"):
        kids.start()
