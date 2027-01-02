"""Sound against an app that lies: it holds a socket and memory it shares with the helper, and no connection
to PipeWire. Here a hostile app writes what it likes into both while somebody else's sound plays."""

import ctypes
import errno
import fcntl
import itertools
import json
import mmap
import os
import random
import socket
import struct
import subprocess
import threading
import time
import wave

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import Desk, wait_for
from test_sound import (  # noqa: F401
    PCM_16,
    SPEAKER,
    Sound,
    bridge,
    connected,
    pytestmark,
    record,
    samples_of,
    tone,
)

OPEN, PLAY, PAUSE, CLOSE, RECORD = 1, 2, 3, 4, 5
RATE = 48000
# In the shared memory: bridge/sound_shared.h.
WRITTEN, SKIP, ON, TAKEN, PLAYED, ASLEEP, RECORDED = 0, 8, 16, 40, 64, 104, 112
RING = 4096


class Hostile:
    """An app that speaks to the socket itself."""

    def __init__(self, label: str = "Hostile"):
        self.socket = socket.socket(fileno=connected("org.kitedroid.hostile", label))
        self.socket.settimeout(5)

    def say(self, what: int, stream: int, *about: int) -> None:
        self.socket.send(struct.pack("<II5i", what, stream, *(*(about or (0, 0, 0, 0)), 0)))

    def open(self, stream: int, rate=RATE, channels=2, form=PCM_16, frames=4800) -> tuple[int, int | None]:
        self.say(OPEN, stream, rate, channels, form, frames)
        said, files, _, _ = socket.recv_fds(self.socket, 64, 1)
        number, problem = struct.unpack("<Ii", said)
        assert number == stream
        return problem, files[0] if files else None


class Player:
    """An app that plays as it should."""

    def __init__(self, label: str = "Call"):
        self.lib = bridge()
        why = ctypes.create_string_buffer(256)
        self.sound = self.lib.kd_sound_open(
            connected(label=label), b"", b"", RATE, 2, PCM_16, RATE // 5, why, len(why)
        )
        assert self.sound, why.value.decode()
        self.lib.kd_sound_start(self.sound)
        self.on, self.taken = True, 0
        self.thread = threading.Thread(target=self._feed, daemon=True)
        self.thread.start()

    def _feed(self) -> None:
        block = tone(RATE, 4800)
        while self.on:
            self.taken = self.lib.kd_sound_write(self.sound, block, 4800, 1)
            if self.taken < 0:
                return

    def heard(self) -> int:
        return self.lib.kd_sound_heard(self.sound)

    def still_plays(self) -> bool:
        before = self.heard()
        time.sleep(0.5)
        return self.heard() - before > RATE // 5

    def close(self) -> None:
        self.on = False
        self.lib.kd_sound_close(self.sound)
        self.thread.join(5)


@pytest.fixture
def desk(monkeypatch):
    with Desk() as one:
        monkeypatch.setenv("XDG_RUNTIME_DIR", str(one.folder / "run"))
        yield one


def streams(desk: Desk) -> dict[str, str]:
    """The state of each stream that plays, by its name."""
    found = [one["info"] for one in json.loads(desk.run(["pw-dump"])) if one["type"].endswith("Node")]
    return {
        one["props"]["node.name"]: one["state"]
        for one in found
        if one["props"].get("media.class") == "Stream/Output/Audio"
    }


def test_what_an_app_holds_is_not_pipewire(desk):
    held = socket.socket(fileno=connected())
    assert held.getsockopt(socket.SOL_SOCKET, socket.SO_TYPE) == socket.SOCK_SEQPACKET
    needs = subprocess.run(["ldd", "build/bridge/libkd_sound.so"], capture_output=True, text=True, check=True)
    assert "libc.so" in needs.stdout and "pipewire" not in needs.stdout


def test_lies_in_the_shared_memory_harm_nobody(desk):
    call = Player()
    hostile = Hostile()
    problem, file = hostile.open(1)
    assert problem == 0
    # The helper would end if the memory it reads could go away.
    with pytest.raises(PermissionError):
        os.ftruncate(file, 0)
    with pytest.raises(PermissionError):
        fcntl.fcntl(file, fcntl.F_ADD_SEALS, fcntl.F_SEAL_WRITE)
    memory = mmap.mmap(file, RING + 4800 * 4)
    struct.pack_into("<i", memory, ON, 1)
    hostile.say(PLAY, 1)
    lies = [2**63 - 1, -(2**63), -1, 4801, 2**32, 10**12]
    chance = random.Random(5)
    for number in range(300):
        for place in (WRITTEN, SKIP, PLAYED):
            struct.pack_into("<q", memory, place, chance.choice(lies))
        if number % 10 == 0:
            # All of it, with the marks, the volume and the futex.
            memory[:128] = chance.randbytes(128)
            struct.pack_into("<i", memory, ON, 1)
        time.sleep(0.01)
    assert call.still_plays()
    call.close()


def test_what_cannot_be_is_refused(desk):
    hostile = Hostile()
    for about in (
        {"rate": 0},
        {"rate": -1},
        {"rate": 2**31 - 1},
        {"channels": 0},
        {"channels": 9},
        {"form": 7},
        {"frames": 0},
        {"frames": -5},
        {"frames": 2**31 - 1},
    ):
        assert hostile.open(1, **about) == (errno.EINVAL, None), about
    assert hostile.open(0)[0] == errno.EINVAL
    assert hostile.open(1)[0] == 0 and hostile.open(1)[0] == errno.EINVAL, "the same number twice"
    # Not more than some, and not too many in a second.
    answers = []
    for number in range(2, 90):
        answers.append(hostile.open(number)[0])
        time.sleep(0.025)
    assert answers.count(0) == 63 and set(answers) == {0, errno.EMFILE}, answers
    # Streams that are not there, and a word that means nothing.
    for what in (PLAY, PAUSE, CLOSE, 99, 2**32 - 1):
        hostile.say(what, 12345)
    hostile.say(CLOSE, 5)
    time.sleep(1)
    assert hostile.open(5)[0] == 0
    # A packet of another size ends its sound, and nobody else's.
    call = Player()
    hostile.socket.send(b"x")
    wait_for(lambda: "Hostile" not in streams(desk), "its streams to go")
    assert call.still_plays()
    call.close()


def test_a_flood_does_not_stop_the_others(desk):
    call = Player()
    hostile = Hostile()
    hostile.socket.setblocking(False)
    until = time.monotonic() + 2
    number = 0
    while time.monotonic() < until:
        number += 1
        try:
            hostile.say(OPEN, number, RATE, 2, PCM_16, 480)
            hostile.say(CLOSE, number)
        except BlockingIOError:
            time.sleep(0.001)
    assert call.still_plays()
    hostile.socket.close()
    wait_for(lambda: list(streams(desk)) == ["Call"], "the hostile one's streams to go")
    call.close()


def test_a_stream_without_sound_sleeps_and_wakes(desk):
    """As of an app that was frozen while it played: the speaker may sleep, and it goes on afterwards."""
    lib, why = bridge(), ctypes.create_string_buffer(256)
    sound = lib.kd_sound_open(connected(label="Frozen"), b"", b"", RATE, 2, PCM_16, 4800, why, len(why))
    lib.kd_sound_start(sound)
    assert lib.kd_sound_write(sound, tone(RATE, 4800), 4800, 1) == 4800
    wait_for(lambda: streams(desk)["Frozen"] == "running", "it to play")
    wait_for(lambda: streams(desk)["Frozen"] != "running", "it to sleep")
    heard = lib.kd_sound_heard(sound)
    for _ in range(10):
        assert lib.kd_sound_write(sound, tone(RATE, 4800), 4800, 1) > 0
    wait_for(lambda: lib.kd_sound_heard(sound) >= heard + 4800 * 8, "it to be heard again")
    lib.kd_sound_close(sound)


def test_a_flush_drops_what_was_written(desk):
    lib, why = bridge(), ctypes.create_string_buffer(256)
    sound = lib.kd_sound_open(connected(), b"", b"", RATE, 2, PCM_16, RATE, why, len(why))
    lib.kd_sound_start(sound)
    lib.kd_sound_write(sound, tone(RATE, RATE), RATE, 1)
    wait_for(lambda: lib.kd_sound_heard(sound) > 4800, "it to play")
    lib.kd_sound_pause(sound)
    lib.kd_sound_flush(sound)
    assert lib.kd_sound_heard(sound) == 0
    lib.kd_sound_start(sound)
    time.sleep(0.5)
    assert lib.kd_sound_heard(sound) == 0, "nothing is left to hear"
    # The whole ring is free again.
    assert lib.kd_sound_write(sound, tone(RATE, RATE), RATE, 0) == RATE
    wait_for(lambda: lib.kd_sound_heard(sound) >= RATE - 1, "the new to play")
    lib.kd_sound_close(sound)


def test_a_speaker_that_comes_later_is_played_to(desk):
    call = Player()
    words = (
        "{ factory.name=support.null-audio-sink node.name=headphones media.class=Audio/Sink"
        " object.linger=true audio.position=[FL FR] priority.session=5000 }"
    )
    desk.run(["pw-cli", "create-node", "adapter", words])
    wait_for(lambda: b"headphones" in desk.run(["pw-dump"]), "the headphones")
    desk.run(["pw-metadata", "0", "default.configured.audio.sink", '{"name":"headphones"}'])

    def linked() -> bool:
        after = desk.run(["pw-link", "-l"]).decode().partition("Call:output_FL")[2].split("\n")[1]
        return "headphones" in after

    wait_for(linked, "the sound to go to the headphones")
    assert call.still_plays()
    call.close()


def test_sound_comes_back_when_pipewire_was_restarted(desk):
    call = Player()
    name = desk.programs.named.get("pipewire", "pipewire")
    desk.programs.started[name].kill()
    wait_for(lambda: call.taken < 0, "the old stream to say that it has ended")
    call.close()
    (desk.folder / "run/pipewire-0").unlink(missing_ok=True)
    (desk.folder / "run/pipewire-0.lock").unlink(missing_ok=True)
    desk.start(["pipewire"], name="pipewire-again")
    wait_for((desk.folder / "run/pipewire-0").exists, "PipeWire")
    again = Player("Again")
    wait_for(lambda: "Again" in streams(desk), "a stream in the new one")
    again.close()


# --- recording (M6.3) ---

MIC = (
    "{ factory.name=support.null-audio-sink node.name=mic media.class=Audio/Source/Virtual"
    " object.linger=true audio.position=[FL FR] }"
)


def choose(desk: Desk, name: str) -> None:
    desk.run(
        ["pw-metadata", "0", "default.configured.audio.source", json.dumps({"name": name}), "Spa:String:JSON"]
    )


def microphone(desk: Desk) -> None:
    """A made-up microphone, chosen, that hears a 440 Hz tone."""
    desk.run(["pw-cli", "create-node", "adapter", MIC])
    wait_for(lambda: b'"mic"' in desk.run(["pw-dump"]), "the made-up microphone")
    choose(desk, "mic")
    film = desk.folder / "tone.wav"
    with wave.open(str(film), "wb") as made:
        made.setparams((2, 2, RATE, 0, "NONE", ""))
        made.writeframes(tone(RATE, RATE * 60))
    # Played nowhere by itself, then led into the microphone: pw-cat cannot aim at a source.
    desk.start(["pw-cat", "--playback", "--target=0", str(film)], name="speaking")
    wait_for(lambda: b"pw-cat:output_FR" in desk.run(["pw-link", "-o"]), "the speaking")
    for side in ("FL", "FR"):
        desk.run(["pw-link", f"pw-cat:output_{side}", f"mic:input_{side}"])


class Recorder:
    """An app that records, through the app's side of the bridge."""

    def __init__(self, may: list[bool]):
        self.may = may
        self.sound = Sound(SPEAKER, "org.kitedroid.ears", "Ears", may=lambda: self.may[0])
        answer, file = self.sound.connection()
        assert file is not None, answer
        self.lib = bridge()
        self.lib.kd_sound_record_open.restype = ctypes.c_void_p
        self.lib.kd_sound_record_open.argtypes = [ctypes.c_int] * 6 + [ctypes.c_char_p, ctypes.c_size_t]
        self.lib.kd_sound_read.restype = ctypes.c_long
        self.lib.kd_sound_read.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_int]
        self.lib.kd_sound_pause.argtypes = [ctypes.c_void_p]
        why = ctypes.create_string_buffer(256)
        self.stream = self.lib.kd_sound_record_open(file, RATE, 1, PCM_16, RATE, 0, why, len(why))
        assert self.stream, why.value.decode()
        self.lib.kd_sound_start(self.stream)

    def second(self) -> tuple[float, int]:
        """The pitch and the loudest sample of half a second recorded from now on."""
        frames = RATE // 2
        into = ctypes.create_string_buffer(RATE * 2)
        # What lay in the ring is thrown away.
        self.lib.kd_sound_read(self.stream, into, RATE, 0)
        self.lib.kd_sound_read(self.stream, into, RATE // 5, 1)
        began = time.monotonic()
        assert self.lib.kd_sound_read(self.stream, into, frames, 1) == frames
        assert 0.3 < time.monotonic() - began < 1.5, "recording does not run at the pace of the sound"
        heard = struct.unpack(f"<{frames}h", into.raw[: frames * 2])
        crossings = sum(1 for a, b in itertools.pairwise(heard) if a <= 0 < b)
        return crossings * 2.0, max(map(abs, heard))

    def captures(self, desk: Desk) -> list[str]:
        found = [one.get("info", {}) for one in json.loads(desk.run(["pw-dump"]))]
        return [
            one["props"]["node.name"]
            for one in found
            if one.get("props", {}).get("media.class") == "Stream/Input/Audio"
        ]

    def close(self) -> None:
        self.lib.kd_sound_close(self.stream)
        self.sound.close()


def test_a_recording_hears_the_chosen_microphone(desk):
    microphone(desk)
    app = Recorder([True])
    wait_for(lambda: app.second()[1] > 1000, "the microphone")
    pitch, loud = app.second()
    assert abs(pitch - 440) < 5 and loud > 5000, (pitch, loud)
    # The desktop's sign shows the app by its name.
    assert app.captures(desk) == ["Ears"]
    app.lib.kd_sound_pause(app.stream)
    wait_for(lambda: not app.captures(desk), "the sign to go")
    app.close()


def test_without_the_persons_yes_a_recording_is_silence(desk):
    microphone(desk)
    may = [False]
    app = Recorder(may)
    assert app.second() == (0.0, 0) and not app.captures(desk)
    may[0] = True
    app.sound.look()
    wait_for(lambda: app.second()[1] > 1000, "the microphone after the yes")
    may[0] = False
    app.sound.look()
    wait_for(lambda: not app.captures(desk), "the microphone to close")
    assert app.second() == (0.0, 0)
    app.close()


def test_a_speakers_monitor_is_never_recorded(desk):
    microphone(desk)
    call = Player()  # what a monitor would give away
    app = Recorder([True])
    wait_for(lambda: app.second()[1] > 1000, "the microphone")
    for chosen in ("silent-speaker.monitor", "silent-speaker"):
        choose(desk, chosen)
        wait_for(lambda: not app.captures(desk), f"nothing to record from {chosen}")
        assert app.second() == (0.0, 0), chosen
    # Nor does a microphone that is gone leave the speaker in its place.
    choose(desk, "mic")
    wait_for(lambda: app.captures(desk), "the microphone again")
    found = json.loads(desk.run(["pw-dump"]))
    ids = [one["id"] for one in found if one.get("info", {}).get("props", {}).get("node.name") == "mic"]
    desk.run(["pw-cli", "destroy", str(ids[0])])
    wait_for(lambda: not app.captures(desk), "the microphone to go")
    assert app.second() == (0.0, 0)
    app.close()
    call.close()


def test_a_hostile_recording_harms_nobody(desk):
    hostile = Hostile()
    for number, about in enumerate(
        [
            (0, 1, PCM_16, 100),
            (RATE, 99, PCM_16, 100),
            (RATE, 1, 7, 100),
            (RATE, 1, PCM_16, -1),
            (RATE, 8, PCM_16, 2**30),
        ],
        1,
    ):
        hostile.say(RECORD, number, *about)
        said, files, _, _ = socket.recv_fds(hostile.socket, 64, 1)
        assert struct.unpack("<Ii", said)[1] == errno.EINVAL and not files, about
    hostile.say(RECORD, 9, RATE, 1, PCM_16, RATE)
    said, files, _, _ = socket.recv_fds(hostile.socket, 64, 1)
    memory = mmap.mmap(files[0], RING + RATE * 2)
    with pytest.raises(PermissionError):
        os.ftruncate(files[0], 0)
    hostile.say(PLAY, 9)
    chance = random.Random(6)
    for _ in range(200):
        struct.pack_into("<q", memory, TAKEN, chance.choice([2**63 - 1, -(2**63), -1, RATE + 1]))
        struct.pack_into("<q", memory, RECORDED, chance.choice([2**63 - 1, -(2**63), 5]))
        struct.pack_into("<i", memory, ON, 1)
        time.sleep(0.005)
    for number in range(10, 100):
        hostile.say(RECORD, number, RATE, 1, PCM_16, 100)
    problems = set()
    for _ in range(90):
        said, files, _, _ = socket.recv_fds(hostile.socket, 64, 1)
        problems.add(struct.unpack("<Ii", said)[1])
        for file in files:
            os.close(file)
    assert problems <= {0, errno.EAGAIN, errno.EMFILE} and problems - {0}, problems
    # The helper is still there, for another app.
    Recorder([False]).close()
