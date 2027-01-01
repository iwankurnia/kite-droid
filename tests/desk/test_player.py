"""Playing a film with MediaPlayer: flash.mp4's picture is shown when its beep is heard, under 20 ms apart
(M5.4, docs/media.md). The picture's time is the player's own word (the test app asks the player to log
each frame's presentation time and the time it was handed to the screen); the sound's time is when the
silent speaker was recorded saying it."""

import os
import re
import shutil
import struct
import subprocess
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import RENDER_NODE, Desk, in_container

pytestmark = pytest.mark.skipif(
    not (
        in_container()
        and shutil.which("sway")
        and Path("/system/bin/app_process64").exists()
        and (Path(__file__).resolve().parents[2] / "build/tests/player.apk").exists()
    ),
    reason="needs the desktop's container with Android in it, and tools/kd build: tools/kd test",
)

ROOT = Path(__file__).resolve().parents[2]
PLAYER_APP = "org.kitedroid.player"
APP_APK = ROOT / "build/tests/player.apk"
FILMS = ROOT / "build/films"
RECORD_RATE = 48000
# The flash film: white for two frames at 25 fps at 1.0 s and 3.0 s, with a 1 kHz beep in the same moment.
FLASH_AT = (1.0, 3.0)
FLASH_PTS = (1000000, 3000000)


def record(desk: Desk) -> tuple[subprocess.Popen, list[tuple[float, int]], bytearray]:
    """Records the silent speaker as raw samples, with the time each read came."""
    command = [
        "pw-record",
        "--target",
        "silent-speaker",
        "-P",
        '{"stream.capture.sink":true}',
        "--latency",
        "256",
        "--rate",
        str(RECORD_RATE),
        "--channels",
        "1",
        "--format",
        "s16",
        "--raw",
        "-",
    ]
    proc = desk.start(command, name="record", stdout=subprocess.PIPE)
    data = bytearray()
    stamps: list[tuple[float, int]] = []

    def hear() -> None:
        while True:
            chunk = os.read(proc.stdout.fileno(), 65536)
            if not chunk:
                return
            data.extend(chunk)
            stamps.append((time.monotonic(), len(data) // 2))

    threading.Thread(target=hear, daemon=True).start()
    return proc, stamps, data


def beeps(data: bytearray, stamps: list[tuple[float, int]]) -> list[float]:
    """When each tone starts, on the clock of time.monotonic()."""
    if not stamps:
        return []
    # The first sample's time: each read came after its samples were made.
    start = min(t - n / RECORD_RATE for t, n in stamps)
    samples = struct.unpack(f"<{len(data) // 2}h", bytes(data[: len(data) // 2 * 2]))
    found = []
    quiet = 9999
    for i, s in enumerate(samples):
        if abs(s) > 300:
            if quiet > 2400:
                found.append(start + i / RECORD_RATE)
            quiet = 0
        else:
            quiet += 1
    return found


def shown(log: str) -> dict[int, float]:
    """Each shown frame's presentation time, in seconds on time.monotonic(), from the player's log."""
    found = {}
    for pts, when in re.findall(r"I player: show (\d+) (\d+)", log):
        found.setdefault(int(pts), int(when) / 1e9)
    return found


def test_flash_and_beep_are_under_20_ms_apart(tmp_path: Path) -> None:
    from test_launch import Home

    if not FILMS.is_dir():
        pytest.skip("needs tools/kd build: the made-up films")
    with Desk(gpu=RENDER_NODE.exists()) as desk:
        home = Home(tmp_path, desk)
        assert home.install(APP_APK) == PLAYER_APP
        own = home.library.folder(PLAYER_APP) / "data/user"
        films = own / "films"
        films.mkdir(parents=True, exist_ok=True)
        shutil.copy2(FILMS / "flash.mp4", films / "flash.mp4")
        home.start_helper()
        recorder, stamps, data = record(desk)
        log = home.data.parent / "state/kite-droid/logs" / f"{PLAYER_APP}.log"
        os.environ["XDG_RUNTIME_DIR"] = str(desk.folder / "run")
        try:
            home.open_entry(PLAYER_APP)
        except AssertionError:
            said = log.read_text(errors="replace") if log.exists() else "no log"
            raise AssertionError(f"app log:\n{said}\nhelper log:\n{desk.log('helper')}") from None
        deadline = time.monotonic() + 45
        while not (log.exists() and "done" in log.read_text(errors="replace")):
            if time.monotonic() > deadline:
                said = log.read_text(errors="replace") if log.exists() else "no log"
                raise AssertionError(f"app log:\n{said}\nhelper log:\n{desk.log('helper')}")
            time.sleep(0.01)
        recorder.terminate()
        recorder.wait(timeout=10)
        said = log.read_text(errors="replace")
        assert "failed:" not in said, said
        assert re.search(r"prepared \d+ 160x120", said), said
        assert "started" in said and "complete" in said, said
        frames = shown(said)
        flashes = [frames[pts] for pts in FLASH_PTS if pts in frames]
        assert len(flashes) == len(FLASH_AT), f"{len(flashes)} flashes shown, log:\n{said}"
        tones = beeps(data, stamps)
        assert len(tones) == len(FLASH_AT), f"{len(tones)} beeps, log:\n{said}"
        gaps = [(t - f) * 1000 for t, f in zip(tones, flashes)]
        assert all(abs(g) < 20 for g in gaps), (
            f"flash and beep are {', '.join(f'{g:+.0f}' for g in gaps)} ms apart; "
            f"flashes {flashes}, beeps {tones}\napp log:\n{said}\nhelper log:\n{desk.log('helper')}"
        )
