"""What passes the checks of messages.py, and what each message keeps."""

import json
import os
import sys
from collections import deque
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "host"))
from kitedroid import messages

AB24 = messages.FOURCC["AB24"]


def memfd(size: int, seal: bool = True) -> int:
    handle = os.memfd_create("test", os.MFD_ALLOW_SEALING)
    os.ftruncate(handle, size)
    if seal:
        import fcntl

        fcntl.fcntl(handle, 1033, messages.F_SEAL_SHRINK)  # F_ADD_SEALS
    return handle


def parse(about: dict, files=()):
    return messages.parse(json.dumps(about).encode(), deque(files))


def test_hello_and_an_unknown_request():
    assert parse({"id": 1, "do": "hello", "version": 3}).version == 3
    assert parse({"id": 2, "do": "fly"}).do == "fly"


def test_an_unknown_event_is_nothing():
    assert parse({"ev": "title", "text": "x"}) is None


def test_shared_memory_keeps_its_file_until_closed():
    message = parse(
        {"ev": "shm", "layer": 1, "buf": 0, "w": 4, "h": 2, "fourcc": AB24, "stride": 16}, [memfd(32)]
    )
    handle = message.files[0]
    os.fstat(handle)
    message.close()
    with pytest.raises(OSError):
        os.fstat(handle)


def test_a_present_takes_its_fence_only_if_it_says_so():
    layer = {"layer": 1, "buf": 0, "x": 0, "y": 0, "w": 4, "h": 2, "dim": 0}
    assert parse({"ev": "present", "layers": [layer], "seq": 1}).files == ()
    fence = memfd(0)
    message = parse({"ev": "present", "layers": [layer], "seq": 2, "fences": 1}, [fence])
    assert message.files == (fence,)
    message.close()
