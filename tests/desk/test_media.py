"""An app's media session as a player on a private session bus: what it says there, that only what the app
offers is done, that a key wakes the app without a window, and that the player goes with the app."""

import json
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import wait_for
from test_background import said
from test_launch import Home, app_ids, box_processes, home, pytestmark  # noqa: F401
from test_life import desk, install_with_times, kite, state  # noqa: F401

TUNES = "org.kitedroid.tunes"
PLAYER = "org.mpris.MediaPlayer2.kitedroid.app_org_2ekitedroid_2etunes"
TESTS = Path(__file__).resolve().parents[2] / "build/tests"


def client(desk, *words: str) -> str:  # noqa: F811
    program = str(Path(__file__).with_name("mpris_client.py"))
    done = subprocess.run(
        [sys.executable, program, *words],
        env=desk.programs.environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


def players(desk) -> list[str]:  # noqa: F811
    return json.loads(client(desk, "names"))


def got(desk) -> dict:  # noqa: F811
    return json.loads(client(desk, "get", PLAYER))


def press(desk, method: str, *more: str) -> None:  # noqa: F811
    client(desk, "call", PLAYER, method, *more)


def test_a_session_is_a_player_and_a_key_reaches_the_app(home, desk):  # noqa: F811
    install_with_times(home, TESTS / "tunes.apk")
    home.open_entry(TUNES)
    # The app paused and played itself through its own controller first.
    wait_for(lambda: said(desk, "tunes play"), "its own controller")
    wait_for(lambda: players(desk) == [PLAYER] and got(desk)["PlaybackStatus"] == "Playing", "the player")
    assert said(desk, f"own controller sees 3 of {TUNES}")

    found = got(desk)
    assert found["Identity"] == "Tunes" and found["DesktopEntry"] == f"kite-droid-{TUNES}"
    offered = {name: found[name] for name in found if name.startswith("Can")}
    assert offered == {
        "CanQuit": False,
        "CanRaise": True,
        "CanControl": True,
        "CanPlay": True,
        "CanPause": True,
        "CanSeek": True,
        "CanGoNext": True,
        "CanGoPrevious": False,
    }
    about = found["Metadata"]
    assert about["xesam:title"] == "<b>Song</b> one" and about["xesam:artist"] == ["Nobody"]
    assert about["mpris:length"] == 200_000_000
    picture = Path(unquote(urlparse(about["mpris:artUrl"]).path))
    assert picture.parent.name == "art" and picture.read_bytes().startswith(b"\x89PNG")
    position = got(desk)["Position"]
    wait_for(lambda: got(desk)["Position"] > position, "the position to go on")

    press(desk, "Previous")
    press(desk, "PlayPause")
    wait_for(lambda: got(desk)["PlaybackStatus"] == "Paused", "it to pause")
    press(desk, "SetPosition", "(ox)", json.dumps(["/org/kitedroid/track/999", 5_000_000]))
    press(desk, "SetPosition", "(ox)", json.dumps([about["mpris:trackid"], 900_000_000_000]))
    press(desk, "SetPosition", "(ox)", json.dumps([about["mpris:trackid"], 7_000_000]))
    wait_for(lambda: said(desk, "tunes seek 7000"), "the seek")
    press(desk, "Seek", "(x)", json.dumps([-(2**62)]))
    wait_for(lambda: said(desk, "tunes seek 0"), "the seek to the start")
    press(desk, "Next")
    wait_for(lambda: got(desk)["Metadata"]["xesam:title"] == "Second", "the next one")
    assert not said(desk, "not offered") and not said(desk, "tunes seek 900000000")

    # Playing is only its word: closed, it is frozen. A key wakes it and brings no window.
    press(desk, "Play")
    wait_for(lambda: got(desk)["PlaybackStatus"] == "Playing", "it to play")
    desk.run(["swaymsg", f'[app_id="kite-droid-{TUNES}"] kill'])
    wait_for(lambda: all(state(pid) == "T" for pid in box_processes(desk, TUNES)), "it to be frozen")
    press(desk, "Pause")
    wait_for(lambda: got(desk)["PlaybackStatus"] == "Paused", "a frozen app to pause")
    assert not app_ids(desk)
    press(desk, "Raise")
    wait_for(lambda: app_ids(desk), "the window")

    picture = Path(unquote(urlparse(got(desk)["Metadata"]["mpris:artUrl"]).path))
    kite(desk, "stop", TUNES)
    wait_for(lambda: not players(desk), "the player to go")
    assert not picture.exists()
