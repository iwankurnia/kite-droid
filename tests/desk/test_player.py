"""What a player takes from the bus and from an app: a valid name of the app's own, only what is offered,
numbers kept within the track, and no more than one picture written at a time."""

import sys
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from gi.repository import Gio

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "host"))
from kitedroid import mpris

APP = "org.example.tunes"


class World:
    def __init__(self, folder: Path) -> None:
        self.now, self.commands, self.timers = 100.0, [], []
        self.player = mpris.Player(
            APP,
            "Our\nName",
            folder,
            lambda *got: self.commands.append(got),
            lambda: self.now,
            self.timer,
        )
        # No bus here: what it would do with one is in test_media.py.
        self.player.connecting = True

    def timer(self, seconds, then):
        self.timers.append(then)
        return lambda: None

    def ask(self, method: str, *words: object) -> list:
        self.commands.clear()
        self.player._asked(mpris.PLAYER, method, words)
        return self.commands


def test_every_app_has_a_name_of_its_own_that_the_bus_takes():
    ids = ["org.a_b.c", "org.a.b_c", "org.a.b.c", "a." + "x" * 300, "o.1"]
    names = [mpris.bus_name(app) for app in ids]
    assert len(set(names)) == len(ids)
    assert all(Gio.dbus_is_name(name) and len(name) <= 255 for name in names), names


def test_only_what_is_offered_is_done_and_numbers_stay_within_the_track(tmp_path):
    world = World(tmp_path)
    playing = mpris.State("playing", duration=60_000, position=10_000, can=frozenset({"pause"}))
    world.player.show(playing, None)
    assert world.player.label == "Our Name"
    for method in ("Next", "Previous", "Play", "Stop"):
        assert world.ask(method) == [], method
    assert world.ask("Seek", 10**9) == [] and world.ask("PlayPause") == [("pause", 0)]

    paused = mpris.State("paused", duration=60_000, position=10_000, can=frozenset({"seek"}))
    world.player.show(paused, None)
    track = world.player._track_path()
    assert world.ask("PlayPause") == []
    assert world.ask("Seek", 2**62) == [("seek", 60_000)]
    assert world.ask("Seek", -(2**62)) == [("seek", 0)]
    assert world.ask("SetPosition", track, -1) == []
    assert world.ask("SetPosition", track, 61_000_000) == []
    assert world.ask("SetPosition", "/other", 1_000_000) == []
    assert world.ask("SetPosition", track, 1_000_000) == [("seek", 1000)]


def test_the_position_goes_on_while_it_plays_and_ends_with_the_track(tmp_path):
    world = World(tmp_path)
    world.player.show(mpris.State("playing", duration=60_000, position=10_000, speed=2.0), None)
    world.now += 5
    assert world.player.position() == 20_000
    world.now += 500
    assert world.player.position() == 60_000


def test_a_picture_that_keeps_changing_is_written_now_and_then(tmp_path):
    world = World(tmp_path / "art")
    pictures = [(1, 1, bytes((shade, 0, 0, 255))) for shade in range(50)]
    for picture in pictures:
        world.player.show(mpris.State("playing"), picture)
    assert world.player.number == 1
    world.now += mpris.PICTURE_SECONDS
    world.timers[-1]()
    assert world.player.number == 2 and list((tmp_path / "art").iterdir()) == [world.player.file]
    world.player.show(None, None)
    assert not list((tmp_path / "art").iterdir())


def test_only_what_changed_is_told_and_a_jump_is_said(tmp_path):
    world, sent = World(tmp_path), []

    class Bus:
        def emit_signal(self, _to, _path, _interface, name, words):
            sent.append((name, words.unpack()))

    world.player.bus, world.player.owned = Bus(), 1
    playing = mpris.State("playing", title="a", duration=60_000, can=frozenset({"pause"}))
    world.player.show(playing, None)
    sent.clear()
    world.now += 5
    world.player.show(mpris.State(**{**vars(playing), "position": 5000}), None)
    assert not sent, "going on as expected is no news"
    world.player.show(mpris.State(**{**vars(playing), "position": 40_000}), None)
    assert sent == [("Seeked", (40_000_000,))]
    sent.clear()
    world.player.show(mpris.State(**{**vars(playing), "position": 40_000, "status": "paused"}), None)
    assert [(name, list(words[1])) for name, words in sent] == [("PropertiesChanged", ["PlaybackStatus"])]
