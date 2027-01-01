"""Links, files and sharing between an app and the desktop, on the hidden desktop: installed test apps, the
desktop's own portals, and a made-up browser and editor that only write down what they were given."""

import json
import stat
import subprocess
import time
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import RENDER_NODE, Desk, wait_for
from kitedroid import logs
from person import Person
from test_launch import CACHE, ROOT, START, Home
from test_launch import pytestmark as needs_android

DOCS = ROOT / "build/tests/docs.apk"
TAKES = ROOT / "build/tests/takes.apk"
MARKOR = CACHE / "net.gsantner.markor_164.apk"
APP, OTHER = "org.kitedroid.docs", "org.kitedroid.takes"

pytestmark = [needs_android, pytest.mark.skipif(not TAKES.exists(), reason="needs tools/kd build")]

# A program of the desktop that only notes what it is given.
MADE_UP = """[Desktop Entry]
Type=Application
Name={name}
Exec={script} %u
MimeType={types};
"""


class World:
    def __init__(self, folder: Path, desk: Desk) -> None:
        self.desk, self.folder = desk, folder
        self.browsed = self._program("browser", "Madeup Browser", "x-scheme-handler/https")
        self.edited = self._program("editor", "Madeup Editor", "text/plain")
        self.home = Home(folder, desk)
        self.you = Person(desk)

    def _program(self, name: str, label: str, types: str) -> Path:
        """Installed for the desktop's own programs, such as its portal."""
        given, script = self.desk.folder / f"{name}.got", self.desk.folder / name
        script.write_text(f'#!/bin/sh\necho "$1" >> {given}\n')
        script.chmod(0o755)
        home = self.desk.folder / "home"
        applications = home / ".local/share/applications"
        applications.mkdir(parents=True, exist_ok=True)
        entry = MADE_UP.format(name=label, script=script, types=types)
        (applications / f"{name}.desktop").write_text(entry)
        # What a desktop's list of programs by type holds, which installing a program writes.
        index = applications / "mimeinfo.cache"
        listed = index.read_text() if index.exists() else "[MIME Cache]\n"
        index.write_text(listed + f"{types}={name}.desktop;\n")
        defaults = home / ".config/mimeapps.list"
        before = defaults.read_text() if defaults.exists() else "[Default Applications]\n"
        defaults.write_text(before + f"{types}={name}.desktop\n")
        return given

    def kite_droid(self, *words: str, succeeds: bool = True) -> str:
        done = subprocess.run(
            ["kite-droid", *words],
            env=self.desk.programs.environment,
            capture_output=True,
            text=True,
            timeout=START,
            check=False,
        )
        assert (done.returncode == 0) is succeeds, done.stdout + done.stderr + self.desk.log("helper")
        return done.stdout + done.stderr

    def window(self, title: str) -> dict | None:
        tree = [json.loads(self.desk.run(["swaymsg", "-t", "get_tree"]))]
        while tree:
            node = tree.pop()
            tree += node.get("nodes", []) + node.get("floating_nodes", [])
            if node.get("pid") and title in (node.get("name") or ""):
                return node
        return None

    def log(self, app: str) -> str:
        try:
            return logs.read(self.folder / "state/kite-droid/logs", app)
        except Exception:  # noqa: BLE001 - not there yet
            return ""

    def said(self, app: str, text: str) -> None:
        deadline = time.monotonic() + START
        while text not in self.log(app):
            assert time.monotonic() < deadline, f"no '{text}' in {self.log(app)[-3000:]}"
            time.sleep(0.1)

    def got(self, file: Path) -> list[str]:
        wait_for(file.exists, f"{file.name}\n{self.desk.log('helper')}")
        return file.read_text().splitlines()


@pytest.fixture
def world(tmp_path):
    with Desk(gpu=RENDER_NODE.exists()) as desk:
        it = World(tmp_path, desk)
        try:
            yield it
        finally:
            print(desk.log("helper")[-3000:], it.log(APP)[-3000:], it.log(OTHER)[-3000:])


def test_a_link_leaves_once_for_a_press(world):
    world.home.install(DOCS)
    world.home.start_helper()
    world.home.open_entry(APP)
    world.said(APP, "docs: ready")

    world.you.press("Link")
    assert world.got(world.browsed) == ["https://example.org/kite?a=1&b=%24(x)"]
    world.you.press("Twice")
    wait_for(lambda: len(world.got(world.browsed)) == 2, "the first of two")
    world.said(APP, "not done outside: the person has not just pressed anything")
    world.you.press("Later")
    deadline = time.monotonic() + START
    while world.log(APP).count("not done outside") < 2:
        assert time.monotonic() < deadline, world.log(APP)[-2000:]
        time.sleep(0.2)
    assert world.got(world.browsed)[1:] == ["https://example.org/first"]


def test_a_file_leaves_as_a_read_only_copy_after_the_persons_choice(world):
    world.home.install(DOCS)
    world.home.start_helper()
    world.home.open_entry(APP)
    world.said(APP, "docs: ready")

    world.you.press("Read")
    window = wait_for(lambda: world.window("Open With"), "the desktop's question")
    world.you.wait_still()
    assert not world.edited.exists(), "opened before the person said with what"
    # The button at the top right; the one program there is, is chosen already.
    place = window["rect"]
    world.you.press(place["x"] + place["width"] - 48, place["y"] + 23)
    [path] = world.got(world.edited)
    copy = Path(path.removeprefix("file://"))
    assert copy.read_text() == "notes of the app"
    assert copy.name == "notes.txt"
    assert stat.S_IMODE(copy.stat().st_mode) & 0o222 == 0, oct(copy.stat().st_mode)


def test_two_apps_share_a_picture(world):
    world.home.install(DOCS)
    world.home.install(TAKES)
    world.home.start_helper()
    world.home.open_entry(APP)
    world.said(APP, "docs: ready")

    world.you.press("Share")
    place = world.you.find_text("Takes")
    # The window takes no press for a moment.
    time.sleep(1.2)
    world.you.press(*place)
    world.said(OTHER, "takes: SEND picture 60x40")
    world.said(OTHER, "takes: may not write")


def test_the_desktop_opens_files_and_claimed_links_with_an_app(world):
    world.home.install(TAKES)
    entry = world.home.menu.entry(OTHER)
    written = entry.read_text()
    assert "MimeType=text/plain;\n" in written and " %U\n" in written, written
    world.home.start_helper()
    note = world.folder / "Documents/n o'te.txt"
    note.parent.mkdir()
    note.write_text("hello")

    world.kite_droid("run", OTHER, note.as_uri())
    world.said(OTHER, "takes: VIEW text [hello]")
    world.said(OTHER, "takes: wrote")
    assert note.read_text() == "hello+taken"

    # Nothing of kite-droid's own, and no link that the app does not claim.
    own = world.folder / "data/kite-droid/apps" / OTHER / "x.txt"
    own.write_text("private")
    world.kite_droid("run", OTHER, str(own))
    world.kite_droid("run", OTHER, "https://example.org/", succeeds=False)
    world.kite_droid("run", OTHER, "file://elsewhere/etc/hostname", succeeds=False)
    wait_for(lambda: "a file was not given" in world.desk.log("helper"), "the refusal")
    assert "private" not in world.log(OTHER)

    world.kite_droid("settings", "links", "on", "--app", OTHER)
    assert "x-scheme-handler/mailto;" in entry.read_text()
    world.kite_droid("run", OTHER, "mailto:someone@example.org")
    world.said(OTHER, "takes: VIEW mailto:someone@example.org")


@pytest.mark.skipif(not MARKOR.exists(), reason="needs tests/apps/fetch.py")
def test_markor_edits_a_file_of_the_desktop_in_place(world):
    world.home.install(MARKOR)
    # Markor opens no file, not even one handed to it, before it has the storage permission.
    world.kite_droid("settings", "documents", "on", "--app", "net.gsantner.markor")
    world.home.start_helper()
    note = world.folder / "Documents/plans.txt"
    note.parent.mkdir()
    note.write_text("first line\n")

    world.kite_droid("run", "net.gsantner.markor", str(note))
    world.you.find_text("first line", START)
    world.you.press("first line")
    world.you.type("kite ")
    # Android's back: Markor saves as its screen goes.
    world.you.key("Escape")
    world.you.key("Escape")
    wait_for(lambda: "kite" in note.read_text(), "the file to change")
    # Markor also makes its own folder in Documents, which the person let it have.
