"""An app's notifications on a desktop with a made-up notification service: nothing before the person's
yes, what is shown is our record's name and escaped words, and a press reaches the app, also a frozen and an
ended one."""

import json
import os
import signal
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import wait_for
from person import Person
from test_background import said
from test_launch import START, Home, app_ids, box_processes, home, pytestmark  # noqa: F401
from test_life import desk, install_with_times, state  # noqa: F401

NOTES = "org.kitedroid.notes"
TESTS = Path(__file__).resolve().parents[2] / "build/tests"


class Notifications:
    def __init__(self, desk, folder: Path) -> None:  # noqa: F811
        self.desk, self.file = desk, folder / "notifications"
        program = Path(__file__).with_name("notify_service.py")
        desk.start([sys.executable, str(program), str(self.file)], name="notifications")
        desk._wait_for_names(["org.freedesktop.Notifications"])

    def log(self) -> list[dict]:
        if not self.file.exists():
            return []
        return [json.loads(line) for line in self.file.read_text().splitlines()]

    def open(self) -> dict[str, dict]:
        """What is on the screen now, by title."""
        found = {}
        for line in self.log():
            if "closed" in line:
                found.pop(line["closed"], None)
            else:
                found[line["number"]] = line
        return {one["title"]: one for one in found.values()}

    def wait(self, title: str) -> dict:
        wait_for(lambda: title in self.open(), f"the notification {title}")
        return self.open()[title]

    def act(self, method: str, number: int, word: str) -> None:
        self.desk.run([sys.executable, "-c", ACT, method, str(number), word])


# What the person does, said to the made-up service.
ACT = """
import sys
from gi.repository import Gio, GLib
method, number, word = sys.argv[1:]
name = "org.freedesktop.Notifications"
Gio.bus_get_sync(Gio.BusType.SESSION).call_sync(
    name, "/org/freedesktop/Notifications", name, method, GLib.Variant("(us)", (int(number), word)),
    None, Gio.DBusCallFlags.NONE, 5000, None,
)
"""


def test_notifications_from_the_question_to_a_press_on_an_ended_app(home, desk, tmp_path):  # noqa: F811
    shown = Notifications(desk, tmp_path)
    install_with_times(home, TESTS / "notes.apk")
    home.open_entry(NOTES)
    you = Person(desk)
    you.find_text("Allow Notes", START)
    assert not shown.log(), "nothing before the yes"
    time.sleep(1.5)
    you.key("Tab")
    you.key("Return")

    message = shown.wait("<b>Apple</b>")
    assert message["app"] == "Notes"
    # Escaped, and without the sign that turns the text round.
    assert message["body"] == "A &lt; B &amp; text"
    assert message["actions"] == ["default", "Open", "b0", "Mark", "inline-reply", "Reply"]
    assert message["hints"]["desktop-entry"] == f"kite-droid-{NOTES}"
    assert message["picture"] == [256, 128, 256 * 128 * 4]
    assert shown.wait("Copying")["hints"]["value"] == 40

    # Closed and frozen: a button reaches it, and its window stays away.
    desk.run(["swaymsg", f'[app_id="kite-droid-{NOTES}"] kill'])
    wait_for(lambda: all(state(pid) == "T" for pid in box_processes(desk, NOTES)), "it to be frozen")
    shown.act("Press", message["number"], "b0")
    wait_for(lambda: said(desk, "notes heard marked"), "the press")
    shown.act("Reply", message["number"], "pear")
    wait_for(lambda: said(desk, "notes heard answered pear"), "the reply")
    assert not app_ids(desk)

    # A press on the message opens it; its foreground service shows quietly.
    shown.act("Press", message["number"], "default")
    wait_for(lambda: app_ids(desk), "the window")
    assert shown.wait("Service")["hints"]["urgency"] == 0

    # Ended for memory: the service's goes, the others stay, and still mean what they did.
    desk.run(["swaymsg", f'[app_id="kite-droid-{NOTES}"] kill'])
    time.sleep(2)
    os.kill(desk.pid_of("helper"), signal.SIGUSR1)
    wait_for(lambda: not box_processes(desk, NOTES), "the app to be ended")
    wait_for(lambda: "Service" not in shown.open(), "the service's notification to go")
    assert "Copying" in shown.open()
    # The log of the earlier run says the same words: it is gone.
    for file in Path(desk.programs.environment["XDG_STATE_HOME"]).rglob("*"):
        if file.is_file() and "notes heard" in file.read_text(errors="replace"):
            file.write_text("")
    shown.act("Press", message["number"], "b0")
    wait_for(lambda: box_processes(desk, NOTES), "the app to be started")
    wait_for(lambda: said(desk, "notes heard marked"), "the press on the ended app")
    assert not app_ids(desk), "no window for a button"

    # Taken back: nothing of it stays.
    desk.run(["kite-droid", "settings", "notifications", "off", "--app", NOTES])
    wait_for(lambda: not shown.open(), "every notification to go")


def test_a_removed_app_leaves_no_notification(home, desk, tmp_path):  # noqa: F811
    shown = Notifications(desk, tmp_path)
    install_with_times(home, TESTS / "notes.apk")
    desk.run(["kite-droid", "settings", "notifications", "on", "--app", NOTES])
    home.open_entry(NOTES)
    shown.wait("Copying")
    desk.run(["kite-droid", "stop", NOTES])
    wait_for(lambda: not shown.open(), "every notification to go")


def test_an_app_that_may_not_notify_is_said_to_run_and_can_be_stopped(home, desk, tmp_path):  # noqa: F811
    # Our parts app has a service in front for 8 seconds after its screen, and does not ask to notify.
    shown = Notifications(desk, tmp_path)
    install_with_times(home, TESTS / "parts.apk")
    home.open_entry("org.kitedroid.parts")
    line = shown.wait("Running in the background")
    assert line["actions"] == ["default", "Open", "b0", "Stop"]
    assert list(shown.open()) == ["Running in the background"], "nothing of the app's own"
    shown.act("Press", line["number"], "b0")
    wait_for(lambda: not box_processes(desk, "org.kitedroid.parts"), "the app to be stopped")
    wait_for(lambda: not shown.open(), "the line to go")
