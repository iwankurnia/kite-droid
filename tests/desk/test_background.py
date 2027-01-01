"""Apps that go on with no window (docs/life.md): a foreground service, the background question, and a start
at login."""

import time
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import Desk, wait_for
from person import Person
from test_launch import APP, START, Home, app_ids, box_processes, home, pytestmark  # noqa: F401
from test_life import desk, install_with_times, kite, state  # noqa: F401


def said(desk: Desk, words: str) -> bool:  # noqa: F811
    logs = Path(desk.programs.environment["XDG_STATE_HOME"]).rglob("*")
    return any(file.is_file() and words in file.read_text(errors="replace") for file in logs)


def test_the_background_question_and_a_start_at_login(home, desk):  # noqa: F811
    parts = "org.kitedroid.parts"
    tests = Path(__file__).resolve().parents[2] / "build/tests"
    # Three seconds on its own word, then the question; its service stays for eight.
    install_with_times(home, tests / "parts.apk", claim=3)
    home.install(tests / "hello.apk")
    at_login = Path(desk.programs.environment["XDG_CONFIG_HOME"]) / "autostart/kite-droid-login.desktop"
    home.open_entry(parts)
    you = Person(desk)
    you.find_text("keep running", START)
    assert not at_login.exists(), "nothing before the yes"
    # Once it has faded in, and its buttons can be pressed.
    time.sleep(1.5)
    # From "Don't allow", which has the focus, to "Allow".
    you.key("Tab")
    you.key("Return")
    wait_for(at_login.exists, "the file for login")
    assert parts not in at_login.read_text()

    helper = desk.programs.started[desk.pid_of("helper")]
    helper.terminate()
    assert helper.wait(20) == 0, desk.log("helper")
    Path(desk.programs.environment["XDG_RUNTIME_DIR"], "kite-droid/control.sock").unlink(missing_ok=True)
    home.start_helper()
    kite(desk, "login")
    # Started, with no window, though it started a screen of its own; and hello, without the yes, was not.
    assert box_processes(desk, parts) and not box_processes(desk, APP)
    wait_for(lambda: said(desk, "parts booted"), "boot completed")
    before = set(box_processes(desk, parts))
    assert not app_ids(desk)
    kite(desk, "run", parts)
    wait_for(lambda: app_ids(desk), "the window")
    assert before <= set(box_processes(desk, parts)), "the same process"

    kite(desk, "settings", "background", "off", "--app", parts)
    assert not at_login.exists()


def test_a_start_without_a_window_and_without_a_claim_ends_by_itself(home, desk):  # noqa: F811
    # Hello claims nothing and may not hear that the computer has started.
    install_with_times(home, Path(__file__).resolve().parents[2] / "build/tests/hello.apk")
    kite(desk, "settings", "background", "on", "--app", APP)
    kite(desk, "login")
    assert not app_ids(desk) and not desk.windows()
    wait_for(lambda: not box_processes(desk, APP), "the app to end")
    # Opened in the middle of such a start, at two moments of it, the app shows itself as always.
    you = Person(desk)
    for wait in (0.2, 0.6):
        login = desk.start(["kite-droid", "login"], name=f"login {wait}")
        wait_for(lambda: box_processes(desk, APP), "the start")
        time.sleep(wait)
        kite(desk, "run", APP)
        you.find_text("Hello from kite-droid", START)
        assert login.wait(START) == 0
        you.press("Press me")
        you.find_text("Pressed")
        kite(desk, "stop", APP)
        (home.library.folder(APP) / "stopped").unlink()


def test_a_foreground_service_keeps_a_closed_app_running(home, desk, tmp_path):  # noqa: F811
    # Our parts app does its round, then closes its last screen with a service in front for 8 seconds.
    # Without the claim it would be frozen a second after that (`closed`), and never end.
    install_with_times(home, Path(__file__).resolve().parents[2] / "build/tests/parts.apk")
    home.open_entry("org.kitedroid.parts")
    wait_for(lambda: app_ids(desk), "the window")
    wait_for(lambda: not app_ids(desk), "the window to go")
    time.sleep(3)
    found = box_processes(desk, "org.kitedroid.parts")
    assert found and not all(state(pid) == "T" for pid in found), "running, not frozen"
    # Opened again it gets a first screen anew, in the same process.
    kite(desk, "run", "org.kitedroid.parts")
    wait_for(lambda: app_ids(desk), "the window again")
    assert set(found) <= set(box_processes(desk, "org.kitedroid.parts")), "the same process"
    wait_for(lambda: not app_ids(desk), "the window to go again")
    wait_for(lambda: not box_processes(desk, "org.kitedroid.parts"), "the app to end")
