"""What passes the checks of messages.py, and what each message keeps."""

import fcntl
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
        fcntl.fcntl(handle, 1033, messages.F_SEAL_SHRINK)  # F_ADD_SEALS
    return handle


def parse(about: dict, files=()):
    return messages.parse(json.dumps(about).encode(), deque(files))


def test_hello_and_an_unknown_request():
    assert parse({"id": 1, "do": "hello", "version": 3}).version == 3
    assert parse({"id": 2, "do": "fly"}).do == "fly"


def test_an_unknown_event_is_nothing():
    assert parse({"ev": "not-yet-known", "text": "x"}) is None


def test_shared_memory_keeps_its_file_until_closed():
    message = parse(
        {"ev": "shm", "layer": 1, "buf": 0, "w": 4, "h": 2, "fourcc": AB24, "stride": 16}, [memfd(32)]
    )
    handle = message.files[0]
    os.fstat(handle)
    message.close()
    with pytest.raises(OSError):
        os.fstat(handle)


def test_shared_memory_may_hold_the_picture_in_16_bits_too():
    shm = {"ev": "shm", "layer": 1, "buf": 0, "w": 256, "h": 256, "fourcc": AB24, "stride": 1024}
    parse(shm, [memfd(6 * 256 * 256)]).close()
    with pytest.raises(messages.BadMessage):
        parse(shm, [memfd(16 * 256 * 256)])


def test_a_title_may_hold_letters_newer_than_this_python():
    assert parse({"ev": "title", "text": "a\u0378\u00a0b"}).text == "a\u0378\u00a0b"
    for wrong in ("a\u202eb", "a\ud800b", "a\u2028b"):
        with pytest.raises(messages.BadMessage):
            parse({"ev": "title", "text": wrong})


def test_a_layer_may_be_cut_off():
    layer = {"layer": 1, "buf": 0, "x": 0, "y": -9, "w": 4, "h": 20, "dim": 0}
    present = {"ev": "present", "seq": 1}
    assert parse({**present, "layers": [layer]}).layers[0].crop is None
    assert parse({**present, "layers": [{**layer, "crop": [-1, 0, 4, 2]}]}).layers[0].crop == (-1, 0, 4, 2)
    for wrong in (
        7,
        [0, 0, 4],
        [0, 0, 4, 0],
        [0, 0, 4, 9000],
        [0, 20000, 4, 2],
        [0, 0, 4, 2.5],
        [0, 0, 4, True],
    ):
        with pytest.raises(messages.BadMessage):
            parse({**present, "layers": [{**layer, "crop": wrong}]})


def test_a_present_takes_its_fence_only_if_it_says_so():
    layer = {"layer": 1, "buf": 0, "x": 0, "y": 0, "w": 4, "h": 2, "dim": 0}
    assert parse({"ev": "present", "layers": [layer], "seq": 1}).files == ()
    fence = memfd(0)
    message = parse({"ev": "present", "layers": [layer], "seq": 2, "fences": 1}, [fence])
    assert message.files == (fence,)
    message.close()


def test_a_clip_takes_as_many_files_as_it_says_and_no_fewer_are_taken():
    line = b'{"do": "clip-set", "id": 4, "words": true, "files": [{"name": "a", "mime": "text/plain"}]}'
    waiting = deque([11, 12, 13])
    request = messages.parse(line, waiting)
    assert (request.do, request.words, request.files) == ("clip-set", True, (11, 12))
    assert request.named == (("a", "text/plain"),) and list(waiting) == [13]
    with pytest.raises(messages.BadMessage):
        messages.parse(line, deque([11]))
    # A question carries nothing, whatever it says it does.
    assert messages.parse(b'{"do": "clip-get", "id": 5, "words": true}', deque([11])).files == ()


def test_a_claim_is_true_or_false_and_nothing_else():
    assert parse({"ev": "service", "on": True}) == messages.ForegroundService(True)
    for wrong in ({"ev": "service"}, {"ev": "service", "on": 1}, {"ev": "service", "on": "yes"}):
        with pytest.raises(messages.BadMessage):
            parse(wrong)


def test_a_notification_is_held_to_its_shape():
    yes = {"quiet": False, "service": False, "summary": False, "screen": True}
    good = {"ev": "notify", "key": "1:", **yes, "title": "t"}
    assert parse(good).words["title"] == "t"
    button = {"label": "b", "screen": False, "reply": False}
    for wrong in (
        {"key": "x" * 500},
        {"title": "x" * 2000},
        {"quiet": 1},
        {"progress": 101},
        {"buttons": [button] * 4},
        {"buttons": [{**button, "label": "x" * 200}]},
        {"blob": "x" * 20000},
    ):
        with pytest.raises(messages.BadMessage):
            parse(good | wrong)


def test_a_notifications_picture_is_small_and_plain_memory():
    yes = {"quiet": False, "service": False, "summary": False, "screen": True}
    good = {"ev": "notify", "key": "1:", **yes, "width": 2, "height": 2}
    handle = memfd(16)
    assert parse(good, [handle]).size == (2, 2)
    with pytest.raises(messages.BadMessage):
        parse(good | {"width": 4000}, [memfd(16)])
    # A pipe would keep the helper waiting for ever.
    reading, writing = os.pipe()
    with pytest.raises(messages.BadMessage, match="plain memory"):
        parse(good, [reading])
    os.close(writing)


def test_a_media_session_is_held_to_its_shape():
    good = {"ev": "media", "on": True, "state": "playing", "duration": 1, "position": 0, "speed": 100}
    good |= {"can": ["play"]}
    assert parse(good).words["speed"] == 1.0
    assert parse({"ev": "media", "on": False}).words is None
    for wrong in (
        {"state": "loud"},
        {"title": "x" * 2000},
        {"position": -1},
        {"duration": 2**63},
        {"speed": 1.5},
        {"can": ["quit"]},
        {"can": [{}]},
        {"width": 4000, "height": 1},
    ):
        with pytest.raises(messages.BadMessage):
            parse(good | wrong, [memfd(16)])


def test_alarms_and_jobs_are_held_to_their_shape():
    assert parse({"ev": "alarm", "token": "a1", "at": 10**13, "wall": True}).at == 10**13
    assert parse({"ev": "job", "token": "j1", "network": ""}).network == ""
    assert parse({"ev": "unschedule", "token": ""}).token == ""
    for wrong in (
        {"ev": "alarm", "token": "a/../b", "at": 1},
        {"ev": "alarm", "token": "x" * 65, "at": 1},
        {"ev": "alarm", "token": "", "at": 1},
        {"ev": "alarm", "token": "a", "at": 10**13},
        {"ev": "alarm", "token": "a", "at": 1.5},
        {"ev": "alarm", "token": "a", "at": 1, "every": -1},
        {"ev": "job", "token": "j", "delay": 2**63},
        {"ev": "job", "token": "j", "network": "wifi"},
        {"ev": "job", "token": "j", "charging": 1},
        {"ev": "job_done", "token": 4},
    ):
        with pytest.raises(messages.BadMessage):
            parse(wrong)


def test_a_media_picture_that_nobody_would_close_is_refused():
    good = {"ev": "media", "on": True, "state": "paused", "duration": 0, "position": 0, "speed": 0}
    good |= {"can": ["play"], "width": 2, "height": 2}
    assert parse(good, [memfd(16)]).size == (2, 2)
    for wrong in ({"on": False}, {"art": "same"}):
        handle = memfd(16)
        with pytest.raises(messages.BadMessage, match="not asked for"):
            parse(good | wrong, [handle])
        with pytest.raises(OSError):
            os.fstat(handle)


def test_half_a_letter_does_not_reach_the_desktops_programs():
    line = b'{"id":1,"do":"share","text":"a\\ud800","subject":"\\udfff","files":[]}'
    message = messages.parse(line, deque())
    assert (message.text, message.subject) == ("a\ufffd", "\ufffd")


def test_shared_memory_in_huge_pages_is_refused():
    try:
        handle = os.memfd_create("huge", os.MFD_ALLOW_SEALING | os.MFD_HUGETLB)
        os.ftruncate(handle, 1 << 21)
    except OSError as error:
        pytest.skip(f"no huge pages here: {error}")
    fcntl.fcntl(handle, 1033, messages.F_SEAL_SHRINK)
    shm = {"ev": "shm", "layer": 1, "buf": 0, "w": 512, "h": 1024, "fourcc": AB24, "stride": 2048}
    with pytest.raises(messages.BadMessage, match="huge pages"):
        parse(shm, [handle])
