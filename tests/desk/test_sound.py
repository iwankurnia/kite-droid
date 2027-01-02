"""Sound out: an app's tone reaches the silent speaker, at the pitch it was written (M5.2)."""

import ctypes
import itertools
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import RENDER_NODE, Desk, in_container, wait_for

pytestmark = pytest.mark.skipif(
    not (in_container() and shutil.which("sway")),
    reason="the desktop is in its own container: tools/kd test",
)

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "host"))
from kitedroid.door.sound import Sound

SOUND = ROOT / "build/bridge/libkd_sound.so"
SPEAKER = ROOT / "build/bridge/libkd_speaker.so"
TEST_APP = "org.kitedroid.test"
# Android's AudioFormat encodings, as bridge/sound.c takes them.
PCM_16 = 2
# The tone, the rates the plan names, and how long each one plays.
TONE = 440.0
RATES = (8000, 44100, 48000, 96000)
SECONDS = 10
# For one rate; the app plays longer.
RATE_SECONDS = 4
# What the silent speaker is recorded at: its own rate.
RECORD_RATE = 48000


def bridge() -> ctypes.CDLL:
    lib = ctypes.CDLL(str(SOUND))
    lib.kd_sound_open.restype = ctypes.c_void_p
    lib.kd_sound_open.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_size_t,
    ]
    lib.kd_sound_write.restype = ctypes.c_long
    lib.kd_sound_write.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_int]
    lib.kd_sound_start.argtypes = [ctypes.c_void_p]
    lib.kd_sound_stop.argtypes = [ctypes.c_void_p]
    lib.kd_sound_flush.argtypes = [ctypes.c_void_p]
    lib.kd_sound_pause.argtypes = [ctypes.c_void_p]
    lib.kd_sound_close.argtypes = [ctypes.c_void_p]
    lib.kd_sound_heard.restype = ctypes.c_long
    lib.kd_sound_heard.argtypes = [ctypes.c_void_p]
    return lib


def connected(app: str = TEST_APP, label: str = "Test App") -> int:
    """An app's end of its sound, as the door gives it."""
    answer, file = Sound(SPEAKER, app, label).connection()
    assert file is not None, answer
    return file


def tone(rate: int, frames: int) -> bytes:
    """A 440 Hz sine, both channels, 16-bit, `frames` frames long."""
    step = 2 * math.pi * TONE / rate
    samples = [int(12000 * math.sin(step * i)) for i in range(frames)]
    return struct.pack(f"<{2 * frames}h", *[s for s in samples for _ in (0, 1)])


def record(desk: Desk, into: Path) -> subprocess.Popen:
    """Starts recording what goes into the silent speaker, into a WAV file at `into`."""
    command = [
        "pw-record",
        "--target",
        "silent-speaker",
        "-P",
        '{"stream.capture.sink":true}',
        "--rate",
        str(RECORD_RATE),
        "--channels",
        "2",
        "--format",
        "s16",
        str(into),
    ]
    return desk.start(command, name="record")


def samples_of(wav: bytes) -> list[int]:
    """The samples of a WAV file, from its data chunk."""
    at = wav.index(b"data") + 8
    return list(struct.unpack(f"<{(len(wav) - at) // 2}h", wav[at : at + (len(wav) - at) // 2 * 2]))


def pitch_and_gaps(stereo: list[int], rate: int) -> tuple[float, float]:
    """The tone's frequency by zero crossings, and the longest run of silence in the middle, in ms."""
    samples = stereo[0::2]
    loud = [i for i, s in enumerate(samples) if abs(s) > 200]
    if not loud:
        return 0.0, 0.0
    first, last = loud[0], loud[-1]
    middle = samples[first:last]
    crossings = sum(1 for a, b in itertools.pairwise(middle) if a <= 0 < b)
    seconds = len(middle) / rate
    longest = run = 0
    for s in middle:
        run = run + 1 if abs(s) <= 200 else 0
        longest = max(longest, run)
    return crossings / seconds, longest * 1000 / rate


@pytest.mark.parametrize("rate", RATES)
def test_a_tone_reaches_the_silent_speaker(rate: int) -> None:
    with Desk() as desk:
        os.environ["XDG_RUNTIME_DIR"] = str(desk.folder / "run")
        lib = bridge()
        why = ctypes.create_string_buffer(256)
        connection = connected()
        frames = rate // 10
        sound = lib.kd_sound_open(
            connection, b"Test App", b"kite-droid-org.kitedroid.test", rate, 2, PCM_16, frames, why, len(why)
        )
        assert sound, why.value.decode()
        heard = desk.folder / f"heard-{rate}.wav"
        recorder = record(desk, heard)
        time.sleep(0.5)
        lib.kd_sound_start(sound)
        written = 0
        total = rate * RATE_SECONDS
        block = tone(rate, frames)
        while written < total:
            took = lib.kd_sound_write(sound, block, frames, 1)
            assert took > 0, "the stream took nothing"
            written += took
        lib.kd_sound_stop(sound)
        time.sleep(0.5)
        lib.kd_sound_close(sound)
        recorder.terminate()
        recorder.wait(timeout=10)
        samples = samples_of(heard.read_bytes())
        frequency, gap = pitch_and_gaps(samples, RECORD_RATE)
        assert abs(frequency - TONE) < 5, f"{rate} Hz: heard {frequency:.1f} Hz"
        assert gap < 5, f"{rate} Hz: {gap:.1f} ms of silence in the middle"


def test_the_volume_control_sees_the_app_name_and_icon() -> None:
    with Desk() as desk:
        os.environ["XDG_RUNTIME_DIR"] = str(desk.folder / "run")
        lib = bridge()
        why = ctypes.create_string_buffer(256)
        connection = connected()
        sound = lib.kd_sound_open(
            connection, b"Test App", b"kite-droid-org.kitedroid.test", 48000, 2, PCM_16, 4800, why, len(why)
        )
        assert sound, why.value.decode()
        try:
            nodes = [
                one["info"]["props"]
                for one in json.loads(desk.run(["pw-dump"]))
                if one.get("type") == "PipeWire:Interface:Node"
                and one.get("info", {}).get("props", {}).get("media.class") == "Stream/Output/Audio"
            ]
            assert len(nodes) == 1, nodes
            props = nodes[0]
            assert props.get("application.name") == "Test App", props
            assert props.get("application.icon-name") == "kite-droid-org.kitedroid.test", props
            assert props.get("media.name") == "Test App", props
        finally:
            lib.kd_sound_close(sound)


# The app of tests/apps/sound, which plays a 440 Hz tone for ten seconds through AudioTrack.
SOUND_APP = "org.kitedroid.sound"
APP_APK = ROOT / "build/tests/sound.apk"


def test_an_app_plays_a_tone_through_the_desktop(tmp_path: Path) -> None:
    from test_launch import Home

    if not APP_APK.exists():
        pytest.skip("needs tools/kd build")
    with Desk(gpu=RENDER_NODE.exists()) as desk:
        home = Home(tmp_path, desk)
        assert home.install(APP_APK) == SOUND_APP
        home.start_helper()
        heard = desk.folder / "app.wav"
        recorder = record(desk, heard)
        home.open_entry(SOUND_APP)
        log = home.data.parent / "state/kite-droid/logs" / f"{SOUND_APP}.log"
        os.environ["XDG_RUNTIME_DIR"] = str(desk.folder / "run")
        # The app's stream: it appears when the track plays and goes when the track has been silent for 3 s.
        seen_at: float | None = None
        gone_at: float | None = None
        deadline = time.monotonic() + 45
        while not (log.exists() and "done" in log.read_text(errors="replace")):
            if time.monotonic() > deadline:
                said = log.read_text(errors="replace") if log.exists() else "no log"
                raise AssertionError(f"app log:\n{said}\nhelper log:\n{desk.log('helper')}")
            if seen_at is None or gone_at is None:
                nodes = [
                    one["info"]["props"]
                    for one in json.loads(desk.run(["pw-dump"]))
                    if one.get("type") == "PipeWire:Interface:Node"
                    and one.get("info", {}).get("props", {}).get("media.class") == "Stream/Output/Audio"
                ]
                if nodes and seen_at is None:
                    seen_at = time.monotonic()
                elif not nodes and seen_at is not None and gone_at is None:
                    gone_at = time.monotonic()
            time.sleep(0.05)
        assert seen_at is not None and gone_at is not None, "the app's stream did not come and go"
        # Ten seconds of tone and three of silence: the stream closes before the app lets the track go.
        assert SECONDS + 2.0 <= gone_at - seen_at <= SECONDS + 5.0, gone_at - seen_at
        recorder.terminate()
        recorder.wait(timeout=10)
        said = log.read_text(errors="replace")
        samples = samples_of(heard.read_bytes())
        frequency, gap = pitch_and_gaps(samples, RECORD_RATE)
        assert "focus 1" in said and "volume 10 of 15" in said, said
        played = re.search(r"played (\d+) position (\d+) timestamp (true|false)(?: at (\d+))?", said)
        assert played and played.group(1) == str(RECORD_RATE * SECONDS), said
        assert played.group(3) == "true", said
        position, stamp = int(played.group(2)), int(played.group(4))
        # The ear is behind what was written by the ring and the output's delay, never by over a second.
        assert RECORD_RATE * SECONDS - RECORD_RATE <= stamp <= RECORD_RATE * SECONDS, said
        assert RECORD_RATE * SECONDS - RECORD_RATE <= position <= RECORD_RATE * SECONDS, said
        left = samples[0::2]
        peak = max(abs(v) for v in left) if left else 0
        start = next((i for i, v in enumerate(left) if v != 0), None)
        around = left[max(0, (start or 0) - 4) : (start or 0) + 24]
        assert abs(frequency - TONE) < 5, (
            f"heard {frequency:.1f} Hz, peak {peak}, {len(left)} frames, first sound at {start}: {around}"
            f"\napp log:\n{said}\nhelper log:\n{desk.log('helper')}"
        )
        assert gap < 5, f"{gap:.1f} ms of silence in the middle"


@pytest.mark.parametrize("mode", ["aaudio", "opensl", "pool vorbis.ogg", "pool mp3.mp3"])
def test_an_app_plays_a_tone_through_aaudio_opensl_and_soundpool(tmp_path: Path, mode: str) -> None:
    from test_launch import Home

    if not APP_APK.exists():
        pytest.skip("needs tools/kd build")
    with Desk(gpu=RENDER_NODE.exists()) as desk:
        home = Home(tmp_path, desk)
        assert home.install(APP_APK) == SOUND_APP
        # The app's native library is unpacked by the install, read-only, as the linker wants; the file beside
        # it picks the way it plays.
        version = home.library.current(SOUND_APP)
        assert (version / "lib/x86_64/libsound.so").exists(), list(version.rglob("*"))
        own = home.library.folder(SOUND_APP) / "data/user"
        own.mkdir(parents=True, exist_ok=True)
        (own / "mode").write_text(mode)
        mode, _, file = mode.partition(" ")
        if file:
            if not (ROOT / "build/films" / file).exists():
                pytest.skip("the films are not made")
            shutil.copy2(ROOT / "build/films" / file, own / file)
        home.start_helper()
        heard = desk.folder / f"{mode}.wav"
        recorder = record(desk, heard)
        log = home.data.parent / "state/kite-droid/logs" / f"{SOUND_APP}.log"
        try:
            home.open_entry(SOUND_APP)
        except AssertionError:
            said = log.read_text(errors="replace") if log.exists() else "no log"
            raise AssertionError(f"app log:\n{said}\nhelper log:\n{desk.log('helper')}") from None
        deadline = time.monotonic() + 30
        while not (log.exists() and "done" in log.read_text(errors="replace")):
            if time.monotonic() > deadline:
                said = log.read_text(errors="replace") if log.exists() else "no log"
                raise AssertionError(f"app log:\n{said}\nhelper log:\n{desk.log('helper')}")
            time.sleep(0.05)
        recorder.terminate()
        recorder.wait(timeout=10)
        said = log.read_text(errors="replace")
        samples = samples_of(heard.read_bytes())
        frequency, gap = pitch_and_gaps(samples, RECORD_RATE)
        if file:
            # Within one play: the quiet ends of an MP3 have crossings of their own.
            begun = next((i for i, v in enumerate(samples) if abs(v) > 1000), 0) // 2 * 2
            frequency, _ = pitch_and_gaps(samples[begun : begun + RECORD_RATE], RECORD_RATE)
        assert f"{mode} " in said, said
        assert abs(frequency - TONE) < 5, f"{mode}: heard {frequency:.1f} Hz\napp log:\n{said}"
        # An MP3 has a little silence at both ends, and the sound plays three times.
        assert gap < (60 if file else 5), f"{mode}: {gap:.1f} ms of silence in the middle"
        assert len(samples) / 2 / RECORD_RATE > 2, said


@pytest.mark.parametrize(
    "mode, answer", [("record", "on"), ("record-aaudio", "on"), ("record-film", "on"), ("record", "off")]
)
def test_an_app_records_the_made_up_microphone(tmp_path: Path, mode: str, answer: str) -> None:
    from test_launch import Home
    from test_sound_door import microphone

    if not APP_APK.exists():
        pytest.skip("needs tools/kd build")
    with Desk(gpu=RENDER_NODE.exists()) as desk:
        os.environ["XDG_RUNTIME_DIR"] = str(desk.folder / "run")
        microphone(desk)
        home = Home(tmp_path, desk)
        home.install(APP_APK)
        own = home.library.folder(SOUND_APP) / "data/user"
        own.mkdir(parents=True, exist_ok=True)
        (own / "mode").write_text(mode)
        home.start_helper()
        desk.run(["kite-droid", "settings", "microphone", answer, "--app", SOUND_APP])
        home.open_entry(SOUND_APP)
        log = home.data.parent / "state/kite-droid/logs" / f"{SOUND_APP}.log"
        said = wait_for(
            lambda: log.exists() and re.search(r"heard (\d+) (\d+)", log.read_text(errors="replace")),
            "what the app heard",
        )
        crossings, loud = int(said[1]), int(said[2])
        if answer == "on":
            assert abs(crossings - TONE) < 10 and loud > 5000, log.read_text()[-3000:]
        else:
            assert loud == 0, log.read_text()[-3000:]
