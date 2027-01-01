"""An installed app of ours asks for the camera, in its box, and a person answers: no, yes, remembered, taken
back while it is stopped and while it runs, and closed during the question."""

import json
import shutil
import time
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import RENDER_NODE, Desk, in_container, wait_for
from person import Person
from test_app_window import HELLO, ROOT
from test_launch import Home, box_processes

APP_FILE = ROOT / "build/tests/asks.apk"
APP = "org.kitedroid.asks"
QUESTION = "Allow Asks to use your camera?"
# A whole Android app starts.
START = 60

pytestmark = pytest.mark.skipif(
    not (
        in_container()
        and shutil.which("sway")
        and Path("/system/bin/app_process64").exists()
        and HELLO.exists()
        and APP_FILE.exists()
    ),
    reason="needs the desktop's container with Android in it, and tools/kd build: tools/kd test",
)


class World:
    def __init__(self, desk: Desk):
        from kitedroid import logs

        self.desk, self.you, self.logs = desk, Person(desk), logs
        self.folder = desk.folder / "person"
        self.folder.mkdir()
        self.home = Home(self.folder, desk)
        self.home.install(APP_FILE)
        self.settings = self.home.library.folder(APP) / "settings.json"
        self.home.start_helper()
        self.seen = 0

    def lines(self) -> list[str]:
        found = self.logs.read(self.folder / "state/kite-droid/logs", APP).splitlines()
        return [line.partition(" asks: asks ")[2] for line in found if " asks: asks " in line]

    def next(self) -> str:
        """The app's next line, which the helper writes to the disk every few seconds only."""
        wait_for(lambda: len(self.lines()) > self.seen, f"a line; helper: {self.desk.log('helper')[-3000:]}")
        self.seen += 1
        return self.lines()[self.seen - 1]

    def start(self) -> str:
        """Starts the app and gives what it says it holds."""
        self.home.open_entry(APP)
        held = self.next()
        assert self.next() == "ready"
        return held

    def stop(self) -> None:
        self.desk.run(["kite-droid", "stop", APP])
        wait_for(lambda: not self.windows("Asks"), "the app to go")

    def settings_off(self) -> None:
        self.desk.run(["kite-droid", "settings", "camera", "off", "--app", APP])

    def windows(self, title: str) -> list[dict]:
        tree = [json.loads(self.desk.run(["swaymsg", "-t", "get_tree"]))]
        found = []
        while tree:
            node = tree.pop()
            tree += node.get("nodes", []) + node.get("floating_nodes", [])
            if node.get("pid") and node.get("name") == title:
                found.append(node)
        return found

    def press(self, words: str) -> None:
        self.desk.run(["swaymsg", '[title="^Asks$"] focus'])
        self.you.wait_still()
        self.you.press(words)

    def question(self, title: str = QUESTION) -> None:
        wait_for(lambda: self.windows(title), f"{title}\n{self.desk.log('helper')[-2000:]}")
        # Its buttons cannot be pressed for the first second.
        time.sleep(1.5)
        self.you.wait_still()

    def say_no(self) -> None:
        # "Don't allow" has the focus.
        self.you.key("Return")

    def say_yes(self) -> None:
        self.you.key("Tab")
        self.you.key("Return")

    def kept(self) -> dict:
        return json.loads(self.settings.read_text()) if self.settings.exists() else {}


@pytest.fixture
def world():
    with Desk(gpu=RENDER_NODE.exists(), size=(1280, 1000)) as desk:
        try:
            yield World(desk)
        finally:
            print("== helper", desk.log("helper")[-6000:])


def test_no_twice_is_the_last_and_the_manifest_bounds_the_questions(world):
    # Vibrating is granted at install; contacts are refused, whatever is answered.
    assert world.start() == "holds false vibrate true contacts false"
    # No RECORD_AUDIO in the manifest: no window, and an answer at once.
    world.press("HEAR")
    assert world.next() == "asked RECORD_AUDIO [-1] holds false explains false"
    world.press("SEE")
    world.question()
    world.say_no()
    assert world.next() == "asked CAMERA [-1, -1] holds false explains true"
    world.press("SEE")
    world.question()
    world.say_no()
    assert world.next() == "asked CAMERA [-1, -1] holds false explains false"
    world.press("SEE")
    assert world.next() == "asked CAMERA [-1, -1] holds false explains false"
    assert not world.windows(QUESTION)
    assert world.kept() == {"camera": False}
    # Notifications have a question of their own.
    world.press("TELL")
    world.question("Allow Asks to send you notifications?")
    world.say_yes()
    assert world.next() == "asked POST_NOTIFICATIONS [0] holds true explains false"


def test_yes_is_remembered_and_taking_it_back_ends_the_app(world):
    world.start()
    world.press("SEE")
    world.question()
    world.say_yes()
    # The contacts, asked for in the same breath, stay refused.
    assert world.next() == "asked CAMERA [0, -1] holds true explains false"
    world.stop()
    assert world.start().startswith("holds true ")
    world.press("SEE")
    assert world.next() == "asked CAMERA [0, -1] holds true explains false"
    # Another setting changed takes nothing back.
    world.desk.run(["kite-droid", "settings", "network", "off", "--app", APP])
    time.sleep(3)
    assert world.windows("Asks")
    # By the settings window.
    world.desk.run(["kite-droid", "settings", APP])
    _, y = world.you.find_text("Camera", START)
    world.you.wait_still()
    window = world.windows("Asks settings")[0]["rect"]
    pressed = time.monotonic()
    world.you.press(window["x"] + window["width"] - 60, y)
    wait_for(lambda: not world.windows("Asks"), "the app to be ended")
    assert time.monotonic() - pressed > 1.5
    assert world.kept()["camera"] is False
    world.desk.run(["swaymsg", '[title="^Asks settings$"] kill'])
    assert world.start().startswith("holds false ")


def test_taken_back_by_the_command_line_while_running_and_while_stopped(world):
    world.start()
    world.press("SEE")
    world.question()
    world.say_yes()
    world.next()
    world.settings_off()
    wait_for(lambda: not world.windows("Asks"), "the app to be ended")
    assert world.start().startswith("holds false ")
    world.stop()
    world.desk.run(["kite-droid", "settings", "camera", "on", "--app", APP])
    assert world.start().startswith("holds true ")
    world.stop()
    world.settings_off()
    assert world.start().startswith("holds false ")
    world.press("SEE")
    assert world.next() == "asked CAMERA [-1, -1] holds false explains false"
    assert not world.windows(QUESTION)


def state(pid: int) -> str:
    return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]


def test_a_frozen_app_loses_what_is_taken_back(world):
    world.start()
    world.press("SEE")
    world.question()
    world.say_yes()
    world.next()
    world.desk.run(["swaymsg", '[title="^Asks$"] kill'])
    # Ten seconds after the window is closed.
    wait_for(lambda: not world.windows("Asks"), "the window to go")
    time.sleep(13)
    processes = box_processes(world.desk, APP)
    assert processes and all(state(pid) == "T" for pid in processes), "frozen"
    world.settings_off()
    wait_for(lambda: not box_processes(world.desk, APP), "the app to be ended")


def test_an_app_that_is_closed_during_its_question_has_no_answer(world):
    world.start()
    world.press("SEE")
    world.question()
    world.stop()
    wait_for(lambda: not world.windows(QUESTION), "the question to go")
    assert world.kept() == {}
    assert world.start().startswith("holds false ")
    world.press("SEE")
    world.question()
