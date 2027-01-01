"""The settings window of an app, with an installed app of ours in its box, a person at the window, and what
each control does seen in the app.

The first part needs no Android: deleting, keeping and counting, and who may have data that was kept."""

import json
import shutil
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

import gi

gi.require_version("Gtk", "4.0")
from desk import RENDER_NODE, Desk, in_container, wait_for
from person import Person
from test_app_window import HELLO, ROOT
from test_launch import Home

sys.path.insert(0, str(ROOT / "host"))
from kitedroid import logs, settings
from kitedroid.door.store import Entry, Store

GADGET = ROOT / "build/tests/gadget.apk"
APP = "org.kitedroid.gadget"
START = 60

with_android = pytest.mark.skipif(
    not (
        in_container()
        and shutil.which("sway")
        and Path("/system/bin/app_process64").exists()
        and HELLO.exists()
        and GADGET.exists()
    ),
    reason="needs the desktop's container with Android in it, and tools/kd build: tools/kd test",
)


class World:
    def __init__(self, desk: Desk):
        self.desk, self.you = desk, Person(desk)
        self.folder = desk.folder / "person"
        self.folder.mkdir()
        self.home = Home(self.folder, desk)
        self.pictures = self.folder / "Pictures"
        self.pictures.mkdir()
        (self.pictures / "mine.txt").write_text("mine")
        self.paper = self.folder / "paper.txt"
        self.paper.write_text("paper")
        self.home.install(GADGET)
        self.app = self.home.library.folder(APP)
        self.data = self.app / "data"
        settings.change(self.app / "settings.json", "pictures", "on")
        Store(self.app / "kept.json").keep("key", Entry(str(self.paper), False, False))
        self.home.start_helper()
        self.seen = 0

    # --- the app ---

    def lines(self) -> list[str]:
        found = logs.read(self.folder / "state/kite-droid/logs", APP).splitlines()
        return [line.partition(" gadget: ")[2] for line in found if " gadget: " in line][self.seen :]

    def said(self, text: str, seconds: float = 30) -> str:
        # The helper writes an app's log to the disk every few seconds only.
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if found := next((line for line in self.lines() if line.startswith(text)), None):
                return found
            time.sleep(0.2)
        raise AssertionError(
            f"the app did not say '{text}'; it said {self.lines()[-12:]}; "
            f"helper: {self.desk.log('helper')[-3000:]}"
        )

    def start(self) -> list[str]:
        """Starts the app, or finds it started, and gives what it said of itself."""
        self.seen += len(self.lines())
        self.home.open_entry(APP)
        self.said("ready")
        return self.lines()

    def again(self) -> list[str]:
        """What it says at its next start, which something else has brought about."""
        self.said("ready")
        return self.lines()

    # --- the window ---

    def focus(self) -> None:
        """The window behind is drawn too faint to be read."""
        self.desk.run(["swaymsg", '[title="Gadget settings"] focus'])
        self.you.wait_still()

    def open(self) -> None:
        self.desk.run(["kite-droid", "settings", APP])
        self.you.find_text("Storage", START)
        self.you.wait_still()

    def titles(self) -> list[str]:
        return [node["name"] for node in self.windows()]

    def windows(self) -> list[dict]:
        tree = [json.loads(self.desk.run(["swaymsg", "-t", "get_tree"]))]
        found = []
        while tree:
            node = tree.pop()
            tree += node.get("nodes", []) + node.get("floating_nodes", [])
            if node.get("pid") and node.get("name"):
                found.append(node)
        return found

    def window(self) -> dict:
        return next(node for node in self.windows() if node["name"] == "Gadget settings")

    def switch(self, beside: str) -> None:
        """A switch stands at the window's right edge, at the height of its words."""
        _, y = self.you.find_text(beside)
        rect = self.window()["rect"]
        self.you.press(rect["x"] + rect["width"] - 42, y + 10)

    def press(self, words: str) -> None:
        self.seen += len(self.lines())
        self.you.press(words)

    def press_cache(self) -> None:
        """ "Clear cache" is read wrongly off the screen: it stands as far left of "Clear data" as
        "Uninstall" stands right of it."""
        x, y = self.you.find_text("Clear data")
        other, _ = self.you.find_text("Uninstall")
        self.seen += len(self.lines())
        self.you.press(2 * x - other, y)

    def gone(self, path: Path) -> None:
        wait_for(lambda: not path.exists(), f"{path.name} to go; helper: {self.desk.log('helper')[-3000:]}")


@pytest.fixture
def world():
    with Desk(gpu=RENDER_NODE.exists(), size=(1280, 1000)) as desk:
        try:
            yield World(desk)
        finally:
            print("== helper", desk.log("helper")[-20000:])


@with_android
def test_taking_back_a_folder_and_a_file_and_the_network(world):
    first = world.start()
    assert {"pictures true", "network true"} <= set(first)
    world.open()
    # The file goes at once; the app hears of it when it asks.
    _, y = world.you.find_text("File")
    rect = world.window()["rect"]
    world.you.press(rect["x"] + rect["width"] - 60, y)
    wait_for(lambda: not Store(world.app / "kept.json").kept, "the picked file to be forgotten")
    # Taking a folder back ends the app, which had it.
    world.press("Remove all")
    wait_for(lambda: "Gadget" not in world.titles(), "the app to be ended")
    assert settings.load(world.app / "settings.json")["pictures"] is False
    # The network counts from the next start, and the window offers that to an app that runs.
    world.start()
    world.focus()
    world.switch("Network")
    wait_for(lambda: not settings.load(world.app / "settings.json")["network"], "the network to be off")
    world.press("Restart Gadget now")
    later = world.again()
    assert {"pictures false", "network false", "data kept"} <= set(later)
    assert world.paper.read_text() == "paper" and (world.pictures / "mine.txt").exists()


@with_android
def test_links_can_be_switched_on(world):
    entry = world.home.menu.entry(APP)
    assert "x-scheme-handler/mailto" not in entry.read_text()
    world.open()
    world.switch("Offer it for links")
    wait_for(lambda: "x-scheme-handler/mailto" in entry.read_text(), "the entry to offer mail links")


def planted(world) -> tuple[Path, Path]:
    """Links in the app's data that point to the person's own files, as an app could make them."""
    folder = world.data / "user/files"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "away").symlink_to(world.pictures)
    (folder / "paper").symlink_to(world.paper)
    return world.pictures / "mine.txt", world.paper


@with_android
def test_cache_and_data_are_cleared_and_nothing_else(world):
    world.start()
    mine, paper = planted(world)
    # A cache that an app has made into a link to the person's folder.
    shutil.rmtree(world.data / "user_de/cache", ignore_errors=True)
    (world.data / "user_de/cache").symlink_to(world.pictures)
    world.open()
    world.press_cache()
    world.you.find_text("Cancel")
    # Return presses the button that has the focus, which is Cancel.
    world.you.key("Return")
    time.sleep(1)
    assert (world.data / "user/cache/made").exists()
    world.press_cache()
    world.press("Delete the cache")
    world.gone(world.data / "user/cache/made")
    assert (world.data / "user/files/kept").exists() and mine.exists()
    later = world.start()
    assert {"data kept", "cache new"} <= set(later)

    world.focus()
    world.press("Clear data")
    world.press("Delete the data")
    world.gone(world.data)
    assert mine.read_text() == "mine" and paper.read_text() == "paper"
    wait_for(lambda: not Store(world.app / "kept.json").kept, "the picked file to be forgotten")
    later = world.start()
    assert {"data new", "cache new", "pictures true"} <= set(later)


@with_android
def test_uninstalling_with_the_data_kept(world):
    world.start()
    world.open()
    world.press("Uninstall")
    world.press("keep the data")
    wait_for(lambda: APP not in world.home.library.installed(), "the app to be gone")
    assert (world.data / "user/files/kept").exists() and not world.home.menu.entry(APP).exists()
    wait_for(lambda: "Gadget settings" not in world.titles(), "the window to close")
    world.home.install(GADGET)
    # Its messages went with it.
    world.seen = 0
    later = world.start()
    # Its data is back; what it was allowed is not.
    assert {"data kept", "pictures false"} <= set(later)


@with_android
def test_uninstalling_everything(world):
    world.start()
    mine, paper = planted(world)
    world.open()
    world.press("Uninstall")
    world.press("Uninstall and delete")
    world.gone(world.app)
    assert not world.home.menu.entry(APP).exists()
    assert mine.read_text() == "mine" and paper.read_text() == "paper"


@with_android
def test_the_app_can_ask_for_its_own_window_after_a_press(world):
    world.start()
    world.press("THEIRS")
    world.said("refused org.kitedroid.takes")
    assert "Gadget settings" not in world.titles()
    world.press("LATE")
    world.said("asked")
    time.sleep(1)
    assert "Gadget settings" not in world.titles()
    world.press("MINE")
    world.said("answers true")
    wait_for(lambda: "Gadget settings" in world.titles(), "the window to open")


@with_android
def test_the_keyboard_alone(world):
    world.open()
    # Escape closes the window; opened again, Tab goes to the first button, Return presses it.
    world.you.key("Escape")
    wait_for(lambda: "Gadget settings" not in world.titles(), "the window to close")
    world.open()
    world.you.key("Tab")
    world.you.key("Return")
    wait_for(
        lambda: not settings.load(world.app / "settings.json")["pictures"], "the folder to be taken back"
    )
    # The keyboard is on the next "Remove": the picked file's.
    world.you.key("Return")
    wait_for(lambda: not Store(world.app / "kept.json").kept, "the picked file to be forgotten")
    # No "Remove" is left: the keyboard is at the storage buttons. Round past them to the network's switch.
    for _ in range(3):
        world.you.key("Tab")
    world.you.key("space")
    wait_for(lambda: not settings.load(world.app / "settings.json")["network"], "the network to be off")


@with_android
def test_a_screen_reader_has_a_name_for_everything_that_can_be_pressed(world):
    program = ROOT / "tests/desk/names_program.py"
    apps, choices = world.home.library.apps, world.folder / "config/kite-droid/settings.json"
    found = json.loads(
        world.desk.run(["env", "GTK_A11Y=test", "python3", str(program), str(apps), str(choices), APP])
    )
    # Two "Remove", "Remove all", three switches, the three of storage, and "Restart", which is hidden.
    assert len(found) == 10 and all(found), found
