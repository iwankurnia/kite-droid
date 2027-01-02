"""Real apps with sound and films: installed as a person would, with their made-up folders. Sound is proved
from the silent speaker's recording and pictures from the test screen, never from a line of a log."""

import itertools
import json
import shutil
import struct
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import RENDER_NODE, SCREEN, Desk
from person import Person
from test_app_window import ROOT, known_apps
from test_film import RECORD_RATE, beeps, record
from test_launch import Home, app_ids, box_processes, pytestmark  # noqa: F401
from test_life import kite, state
from test_media import client, players

sys.path.insert(0, str(ROOT / "tests/apps"))
import fetch

FILMS = ROOT / "build/films"
ALLOWED = ("pictures", "videos", "music", "documents")


class Real:
    """One installed app on a phone-shaped screen, with a song and a film of the person's."""

    def __init__(self, desk: Desk, folder: Path, name: str) -> None:
        app = next(one for one in known_apps() if one["name"] == name)
        package = fetch.package_file(app)
        if not fetch.is_pinned_file(package, app):
            pytest.skip("not fetched: tests/apps/fetch.py")
        desk.run(["swaymsg", "output", SCREEN, "scale", "2"])
        self.desk, self.you, self.app, self.folder = desk, Person(desk), app["id"], folder
        self.home = Home(folder, desk)
        for one, made in (("Music", "long.mp3"), ("Videos", "flash.mp4")):
            (folder / one).mkdir()
            shutil.copy2(FILMS / made, folder / one / made)
        self.home.install(package)
        kept = dict.fromkeys(ALLOWED, True) | {"notifications": True}
        (self.home.library.folder(self.app) / "settings.json").write_text(json.dumps(kept))
        self.home.start_helper()

    def start(self) -> None:
        kite(self.desk, "run", self.app)

    def log(self) -> str:
        log = self.home.data.parent / "state/kite-droid/logs" / f"{self.app}.log"
        return log.read_text(errors="replace") if log.exists() else ""

    def words(self) -> str:
        return " / ".join(" ".join(word for word, _, _ in line) for line in self.you.read())


@pytest.fixture
def real(request, tmp_path):
    with Desk(gpu=RENDER_NODE.exists(), size=(720, 1280)) as desk:
        it = Real(desk, tmp_path, request.param)
        try:
            yield it
        finally:
            print(desk.log("helper")[-3000:], it.log()[-6000:])


def heard(data: bytearray, from_sample: int = 0) -> tuple[float, float]:
    """The loudness (root mean square) and the pitch of what was recorded from there on."""
    half = data[from_sample * 2 : len(data) // 2 * 2]
    samples = struct.unpack(f"<{len(half) // 2}h", bytes(half))
    if not samples:
        return 0.0, 0.0
    loud = (sum(one * one for one in samples) / len(samples)) ** 0.5
    rises = sum(a < 0 <= b for a, b in itertools.pairwise(samples))
    return loud, rises * RECORD_RATE / len(samples)


def within(seconds: float, condition, what: str) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, f"not within {seconds} s: {what}"
        time.sleep(0.2)


@pytest.mark.parametrize("real", ["Shattered Pixel Dungeon"], indirect=True)
def test_the_music_of_a_game_is_heard(real):
    recorder, _, data = record(real.desk)
    real.start()

    def plays() -> bool:
        # Three seconds that are loud throughout: music, not one click of a button.
        last = len(data) // 2 - 3 * RECORD_RATE
        return last > 0 and all(
            heard(data[: (last + n * RECORD_RATE) * 2 + 2 * RECORD_RATE], last + n * RECORD_RATE)[0] > 100
            for n in range(3)
        )

    within(40, plays, "three seconds of the game's music")
    recorder.terminate()


@pytest.mark.parametrize("real", ["Fossify Music"], indirect=True)
def test_a_music_player_plays_a_song_with_its_title_and_cover(real):
    real.start()
    real.you.press(*real.you.find_text("Tracks", 30), still=False)
    recorder, _, data = record(real.desk)
    real.you.press(*real.you.find_text("Long Kite Song", 10), still=False)

    def plays() -> bool:
        loud, pitch = heard(data, max(0, len(data) // 2 - RECORD_RATE))
        return loud > 1000 and abs(pitch - 440) < 5

    within(20, plays, "the song's tone")
    # The small player at the foot opens the large one, with the cover over half of it.
    real.you.press(*real.you.find_text("Long Kite Song", 10), still=False)

    def cover() -> bool:
        seen = real.you.picture().pixels
        pixels = [seen[i : i + 3] for i in range(0, len(seen), 3 * 101)]
        magenta = sum(r > 200 and g < 60 and b > 200 for r, g, b in pixels)
        return magenta > len(pixels) / 4

    within(20, cover, "the cover on the screen")
    real.you.find_text("Long Kite Song", 10)
    recorder.terminate()


def beside_the_middle(real) -> str:
    """A patch of the screen where a film's picture is and a player's play button is not: "W" white, "D" the
    flash film's dark grey (not the black around a picture), "-" anything else. A patch, as a picture of the
    whole screen takes longer than a flash lasts."""
    patch = ["grim", "-t", "ppm", "-g", "30,290 60x60", "-s", "0.5", "-"]
    pixels = real.desk.run(patch).split(b"\n", 3)[3]
    if min(pixels) > 225:
        return "W"
    if 12 < min(pixels) and max(pixels) < 30:
        return "D"
    return "-"


def flashes_and_beeps(real, play) -> tuple[list[float], list[float]]:
    """Has `play` start the flash film and returns when its two white flashes were on the screen, and when its
    beeps came from the speaker."""
    recorder, stamps, data = record(real.desk)
    play()
    seen: list[tuple[float, str]] = []
    deadline = time.monotonic() + 40
    white: list[float] = []
    while time.monotonic() < deadline and len(white) < 2:
        kind = beside_the_middle(real)
        now = time.monotonic()
        # A flash counts where the picture was the film's dark just before: a white page is none.
        if kind == "W" and seen and seen[-1][1] == "D":
            white.append(now)
        if not seen or seen[-1][1] != kind:
            seen.append((now, kind))
    # The second beep may still be on its way as the second flash is seen.
    time.sleep(0.5)
    sounds = beeps(data, stamps)
    recorder.terminate()
    said = "".join(kind for _, kind in seen)
    assert len(white) >= 2, f"no two flashes on the screen: {said}, beeps {len(sounds)}"
    return white, sounds


def apart(real, white: list[float], sounds: list[float]) -> None:
    assert len(sounds) >= 2 and abs(sounds[1] - sounds[0] - 2) < 0.1, sounds
    assert abs(white[1] - white[0] - 2) < 0.25, white
    # By pictures taken in turn: good to a tenth of a second, not to the 20 ms of the players' test.
    print("APART", real.app, [round((w - s) * 1000) for w, s in zip(white, sounds)])


@pytest.mark.parametrize("real", ["VLC"], indirect=True)
def test_vlc_plays_a_film_with_picture_and_sound(real):
    film = str(real.folder / "Videos/flash.mp4")
    white, sounds = flashes_and_beeps(real, lambda: kite(real.desk, "run", real.app, film))
    # Its log says which decoder: 2130708361 is Android's format for a picture that goes to a surface, which
    # VLC gets from MediaCodec alone, not from a decoder of its own.
    assert "libvlc decoder: output: 2130708361" in real.log()
    if not sounds:
        # docs/media.md, "Known faults". The picture above is checked all the same.
        pytest.xfail("VLC writes its first quarter second of sound and no more")
    apart(real, white, sounds)


@pytest.mark.parametrize("real", ["Fossify Gallery"], indirect=True)
def test_a_gallery_plays_a_film_with_picture_and_sound(real):
    kite(real.desk, "run", real.app, str(real.folder / "Videos/flash.mp4"))
    real.you.find_text("flash.mp4", 30)
    # The play button in the middle of the picture.
    apart(real, *flashes_and_beeps(real, lambda: real.you.press(180, 320, still=False)))


def window_of(real, app_id: str) -> dict:
    tree = [json.loads(real.desk.run(["swaymsg", "-t", "get_tree"]))]
    while tree:
        node = tree.pop()
        tree += node.get("nodes", []) + node.get("floating_nodes", [])
        if node.get("app_id") == app_id:
            return node["rect"]
    raise LookupError(f"no window of {app_id}")


def add_local_folder(real, folder: str) -> None:
    """In AntennaPod: the episodes of a folder of the person's, picked in the desktop's own file window."""
    for word in ("More", "Add podcast", "Add local folder", folder):
        real.you.press(*real.you.find_text(word, 30), still=False)
        time.sleep(1)
    # The desktop's window is wider than a phone's screen: its button to accept is off it at this scale.
    real.desk.run(["swaymsg", "output", SCREEN, "scale", "1"])
    time.sleep(1)
    place = window_of(real, "xdg-desktop-portal-gtk")
    real.you.press(place["x"] + place["width"] - 48, place["y"] + 23, still=False)
    time.sleep(1)
    real.desk.run(["swaymsg", "output", SCREEN, "scale", "2"])


@pytest.mark.parametrize("real", ["AntennaPod"], indirect=True)
def test_an_episode_plays_as_the_desktops_player_and_goes_on_with_its_window_closed(real):
    """The last lines of M7.3 and M7.4."""
    tapes = real.folder / "Documents/Tapes"
    tapes.mkdir(parents=True)
    shutil.copy2(FILMS / "long.mp3", tapes / "long.mp3")
    real.start()
    add_local_folder(real, "Tapes")
    _, row = real.you.find_text("Long Kite Song", 30)
    recorder, _, data = record(real.desk)
    # The play button at the end of the episode's line.
    real.you.press(324, row, still=False)
    name = "org.mpris.MediaPlayer2.kitedroid.app_de_2edanoeh_2eantennapod"
    within(20, lambda: players(real.desk) == [name], "its player on the bus")

    def found() -> dict:
        return json.loads(client(real.desk, "get", name))

    def tone() -> bool:
        loud, pitch = heard(data, max(0, len(data) // 2 - RECORD_RATE))
        return loud > 1000 and abs(pitch - 440) < 5

    def moves() -> bool:
        before = found()["Position"]
        time.sleep(1)
        return found()["PlaybackStatus"] == "Playing" and found()["Position"] > before

    within(20, moves, "Playing, with the position going on")
    within(10, tone, "the episode's tone")
    assert found()["Metadata"]["xesam:title"] == "Long Kite Song"

    client(real.desk, "call", name, "Pause")
    within(10, lambda: found()["PlaybackStatus"] == "Paused", "Paused")
    within(10, lambda: heard(data, max(0, len(data) // 2 - RECORD_RATE))[0] < 50, "silence")
    held = found()["Position"]
    time.sleep(1)
    assert found()["Position"] == held
    client(real.desk, "call", name, "Play")
    within(10, moves, "Playing again")

    real.desk.run(["swaymsg", f'[app_id="kite-droid-{real.app}"] kill'])
    within(10, lambda: not app_ids(real.desk), "the window to be gone")
    # Longer than the half second in which a resting app is frozen, and than the ten seconds of being woken.
    time.sleep(15)
    assert moves() and tone(), found()["PlaybackStatus"]
    states = [state(pid) for pid in box_processes(real.desk, real.app)]
    assert states and "T" not in states, states
    recorder.terminate()
