"""Android's MediaProjection in its box: a person says yes, the app reads the test's own screen, and each way
of ending it reaches the app (M6.4, docs/screen.md)."""

import os
import re
import shutil
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import RENDER_NODE, Desk, in_container
from person import Person
from test_app_window import HELLO, ROOT
from test_launch import Home

sys.path.insert(0, str(ROOT / "host"))

APP_FILE = ROOT / "build/tests/share.apk"
APP = "org.kitedroid.share"
# A window that changes its colour with every frame of the screen, and covers it all: the middle is looked at.
MOVING = """
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk

frames = 0

def tick(window, _):
    global frames
    frames += 1
    looks.load_from_data(f"window {{ background: rgb({frames * 8 % 256}, 120, 40); }}", -1)
    return True

Gtk.init()
looks = Gtk.CssProvider()
Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), looks, 800)
window = Gtk.Window()
window.add_tick_callback(tick)
window.fullscreen()
window.present()
GLib.MainLoop().run()
"""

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
    def __init__(self, desk: Desk, plan: str) -> None:
        self.desk, self.you = desk, Person(desk)
        folder = desk.folder / "person"
        folder.mkdir()
        self.home = Home(folder, desk)
        self.home.install(APP_FILE)
        self.log = folder / "state/kite-droid/logs" / f"{APP}.log"
        desk.run(["kite-droid", "settings", "notifications", "off", "--app", APP])
        own = self.home.library.folder(APP) / "data/user"
        own.mkdir(parents=True, exist_ok=True)
        (own / "plan").write_text(plan)
        self.home.start_helper()
        self.home.open_entry(APP)

    def said(self) -> str:
        return self.log.read_text(errors="replace") if self.log.exists() else ""

    def line(self, words: str, timeout: float = 40) -> str:
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            if found := re.search(rf"share: share {words}(.*)", self.said()):
                return found[1].strip()
            if "KD-CRASH" in self.said():
                break
            time.sleep(0.2)
        raise AssertionError(
            f"no '{words}':\n{self.said()[-6000:]}\n== helper\n{self.desk.log('helper')[-3000:]}"
        )

    def when(self, words: str) -> float:
        """When the app said this, by its own clock, which is the desktop's monotonic one. The log's file is
        written some seconds later, to spare the battery, so that when a line shows says nothing."""
        return int(self.line(words)) / 1000

    def answer(self, button: str) -> float:
        """Presses it, and says when: finding the words on the screen takes a while, and is not counted."""
        place = self.you.find_text(button)
        pressed = time.monotonic()
        self.you.press(*place, still=False)
        return pressed


@pytest.fixture
def desk():
    with Desk(gpu=RENDER_NODE.exists()) as one:
        yield one


def test_a_yes_shows_the_screen_and_stop_ends_it(desk):
    world = World(desk, "watch")
    world.answer("Share screen")
    world.line("started")
    got = world.line("picture 1 ", 60)
    corner, middle = re.findall(r"(\d+,\d+,\d+)", got)
    # The screen is wider than the display: black above, the screen in the middle.
    assert corner == "0,0,0" and middle != "0,0,0", got
    pressed = world.answer("Stop")
    assert world.when("stopped") - pressed < 2


@pytest.mark.parametrize("plan", ["stop", "end service"])
def test_the_app_ends_it(desk, plan):
    world = World(desk, plan)
    world.answer("Share screen")
    world.line("picture 1 ", 60)
    assert world.when("stopped") - world.when("ending") < 2


def test_a_no_gives_nothing(desk):
    world = World(desk, "watch")
    world.answer("Don’t share")
    world.line("refused")
    assert "share started" not in world.said()


def test_no_share_without_the_service(desk):
    world = World(desk, "no service")
    world.answer("Share screen")
    assert "FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION" in world.line("not allowed: ")


def processor_seconds(root: int) -> float:
    """What this process and all that came from it have used so far."""
    children: dict[int, list[int]] = {}
    used: dict[int, int] = {}
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            words = stat.read_text().rsplit(")", 1)[1].split()
        except OSError:
            continue
        process = int(stat.parent.name)
        children.setdefault(int(words[1]), []).append(process)
        used[process] = int(words[11]) + int(words[12])
    total, waiting = 0, [root]
    while waiting:
        process = waiting.pop()
        total += used.get(process, 0)
        waiting += children.get(process, [])
    return total / os.sysconf("SC_CLK_TCK")


def test_a_moving_screen_gives_20_pictures_a_second(desk):
    world = World(desk, "watch")
    world.answer("Share screen")
    world.line("picture 1 ", 60)
    moving = desk.folder / "moving.py"
    moving.write_text(MOVING)
    desk.start([sys.executable, str(moving)], name="moving")
    time.sleep(3)
    began, before = time.monotonic(), processor_seconds(desk.pid_of("helper"))
    time.sleep(10)
    ended, after = time.monotonic(), processor_seconds(desk.pid_of("helper"))
    # The log's file is written some seconds later.
    time.sleep(6)
    taken = [
        (corner, middle, int(at) / 1000)
        for corner, middle, at in re.findall(
            r"share picture \d+ corner ([\d,]+) middle ([\d,]+) at (\d+)", world.said()
        )
    ]
    taken = [one for one in taken if began <= one[2] < ended]
    rate, core = len(taken) / (ended - began), (after - before) / (ended - began)
    print(f"\n{rate:.1f} pictures a second, {core:.1%} of one core")
    assert {corner for corner, _, _ in taken} == {"0,0,0"}, desk.log("moving")
    assert len({middle for _, middle, _ in taken}) > 5, "the pictures do not change"
    assert 20 <= rate <= 31 and core < 0.2
