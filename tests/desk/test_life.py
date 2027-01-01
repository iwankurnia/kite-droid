"""The life of a real Android app in the helper (docs/life.md): closed or hidden it saves and is frozen, it
comes back as it was, also after its process was ended, and nothing stays frozen that somebody waits for."""

import os
import signal
import subprocess
import time
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import RENDER_NODE, Desk, wait_for
from person import Person
from test_launch import APP, START, Home, app_ids, box_processes, home, pytestmark  # noqa: F401

# Seconds, for a helper that is not to keep a test waiting; what a person does to make memory short; and,
# because sway 1.10 never says that a window cannot be seen, the word of a desktop that does.
TIMES = """
import signal
from gi.repository import GLib
from kitedroid import life_rules
times = life_rules.Times(hidden=2, closed=1, claim={claim}, woken=2, kept={kept})
life_rules.DEFAULTS.update(dict.fromkeys(life_rules.Power, times))
made = daemon.Helper.__init__
def init(self, *words):
    made(self, *words)
    GLib.unix_signal_add(0, signal.SIGUSR1, lambda: self.keeper.tell("memory_short") or True)
    GLib.unix_signal_add(0, signal.SIGUSR2, lambda: turn(self) or True)
def turn(helper):
    for app in helper.apps.values():
        window = app.window
        if "_state" in vars(window):
            del window._state
        else:
            seen = window._state
            window._state = lambda seen=seen: {{**seen(), "visible": False}}
        window._changed()
daemon.Helper.__init__ = init
"""
WORD = "apple"


@pytest.fixture
def desk():
    with Desk(gpu=RENDER_NODE.exists()) as it:
        try:
            yield it
        finally:
            print("== helper", it.log("helper")[-6000:])
            for file in Path(it.programs.environment.get("XDG_STATE_HOME", "/none")).rglob("*"):
                if file.is_file():
                    print("== log", file.name, file.read_text(errors="replace")[-4000:])


def install_with_times(home: Home, apk: Path, kept: float = 600, claim: float = 600) -> None:  # noqa: F811
    home.install(apk)
    script = home.helper.read_text()
    end = "sys.exit(daemon.serve"
    home.helper.write_text(script.replace(end, TIMES.format(kept=kept, claim=claim) + end))
    home.start_helper()


def start(home: Home, desk: Desk, kept: float = 600) -> Person:  # noqa: F811
    install_with_times(home, Path(__file__).resolve().parents[2] / "build/tests/hello.apk", kept)
    home.open_entry(APP)
    you = Person(desk)
    you.find_text("Hello from kite-droid", START)
    return you


def kite(desk: Desk, *words: str) -> None:
    done = subprocess.run(
        ["kite-droid", *words],
        env=desk.programs.environment,
        capture_output=True,
        text=True,
        timeout=START,
        check=False,
    )
    assert done.returncode == 0, done.stderr + desk.log("helper")


def sway(desk: Desk, command: str) -> None:
    desk.run(["swaymsg", f'[app_id="kite-droid-{APP}"] {command}'])


def state(pid: int) -> str:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except OSError:
        return "gone"


def frozen(desk: Desk) -> bool:
    found = box_processes(desk, APP)
    return bool(found) and all(state(pid) == "T" for pid in found)


def saved(home: Home) -> bool:  # noqa: F811
    return any(home.library.folder(APP).rglob(".kite-droid-state"))


def type_a_word(desk: Desk, you: Person) -> None:
    you.press("Write here")
    you.type(WORD + " ")
    you.find_text(WORD)


def test_a_closed_window_freezes_the_app_and_it_comes_back_as_it_was(home, desk):  # noqa: F811
    you = start(home, desk)
    type_a_word(desk, you)
    before = box_processes(desk, APP)
    sway(desk, "kill")
    wait_for(lambda: not app_ids(desk), "the window to go")
    wait_for(lambda: frozen(desk), "the app to be frozen")
    assert saved(home), "saved before it was frozen"
    begun = time.monotonic()
    kite(desk, "run", APP)
    took = time.monotonic() - begun
    you.find_text(WORD)
    assert box_processes(desk, APP) == before, "the same process"
    assert took < 5, took
    assert not frozen(desk)


def test_opened_again_while_it_saves_it_goes_on(home, desk):  # noqa: F811
    you = start(home, desk)
    type_a_word(desk, you)
    for wait in (0, 0.9, 1.05):
        wait_for(lambda: app_ids(desk), "the window " + str(wait))
        sway(desk, "kill")
        wait_for(lambda: not app_ids(desk), "the window to go")
        time.sleep(wait)
        kite(desk, "run", APP)
        you.find_text(WORD)
    time.sleep(3)
    assert not frozen(desk), "nothing left over freezes it later"
    you.press("Press me")
    you.find_text("Pressed")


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


def test_a_hidden_window_is_frozen_and_thaws_when_it_is_looked_at(home, desk):  # noqa: F811
    you = start(home, desk)
    os.kill(desk.pid_of("helper"), signal.SIGUSR2)
    wait_for(lambda: frozen(desk), "the app to be frozen")
    os.kill(desk.pid_of("helper"), signal.SIGUSR2)
    wait_for(lambda: not frozen(desk), "the app to go on")
    you.press("Press me")
    you.find_text("Pressed")


def test_ended_for_being_unused_it_starts_again_with_what_was_in_it(home, desk):  # noqa: F811
    you = start(home, desk, kept=2)
    type_a_word(desk, you)
    before = box_processes(desk, APP)
    sway(desk, "kill")
    wait_for(lambda: not box_processes(desk, APP), "the app to be ended")
    assert saved(home)
    kite(desk, "run", APP)
    you.find_text(WORD, START)
    assert box_processes(desk, APP) != before
    assert not saved(home), "what was restored is taken away"


def test_short_memory_ends_a_hidden_app_and_its_window_starts_it_again(home, desk):  # noqa: F811
    you = start(home, desk)
    type_a_word(desk, you)
    os.kill(desk.pid_of("helper"), signal.SIGUSR2)
    wait_for(lambda: frozen(desk), "the app to be frozen")
    os.kill(desk.pid_of("helper"), signal.SIGUSR1)
    wait_for(lambda: not box_processes(desk, APP), "the app to be ended")
    assert app_ids(desk) == [f"kite-droid-{APP}"], "its window stays"
    os.kill(desk.pid_of("helper"), signal.SIGUSR2)
    you.find_text(WORD, START)
    assert box_processes(desk, APP) and app_ids(desk) == [f"kite-droid-{APP}"]


@pytest.mark.parametrize("words", [("stop", APP), ("remove", APP)], ids=["stop", "remove"])
def test_a_frozen_app_is_stopped_and_removed(home, desk, words):  # noqa: F811
    start(home, desk)
    sway(desk, "kill")
    wait_for(lambda: frozen(desk), "the app to be frozen")
    kite(desk, *words)
    wait_for(lambda: not box_processes(desk, APP), "the box to end")


def test_no_frozen_box_outlives_a_helper_that_is_killed(home, desk):  # noqa: F811
    start(home, desk)
    sway(desk, "kill")
    wait_for(lambda: frozen(desk), "the app to be frozen")
    os.kill(desk.pid_of("helper"), signal.SIGKILL)
    wait_for(lambda: not box_processes(desk, APP), "the box to end")


def test_a_helper_that_is_ended_lets_the_apps_save_first(home, desk):  # noqa: F811
    you = start(home, desk)
    type_a_word(desk, you)
    helper = desk.programs.started[desk.pid_of("helper")]
    helper.terminate()
    assert helper.wait(20) == 0, desk.log("helper")
    assert saved(home) and not box_processes(desk, APP)


def said(desk: Desk, words: str) -> bool:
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
