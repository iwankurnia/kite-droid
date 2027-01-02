"""Android's MediaProjection in its box: a person says yes, the app reads the test's own screen, and each way
of ending it reaches the app (M6.4, docs/screen.md)."""

import re
import shutil
import subprocess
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

    def answer(self, button: str) -> None:
        self.you.press(button)


@pytest.fixture
def desk():
    with Desk(gpu=RENDER_NODE.exists()) as one:
        yield one


def test_a_yes_shows_the_screen_and_stop_ends_it(desk):
    world = World(desk, "watch")
    world.answer("Share")
    world.line("started")
    got = world.line("picture 1 ", 60)
    corner, middle = re.findall(r"(\d+,\d+,\d+)", got)
    # The screen is wider than the display: black above, the screen in the middle.
    assert corner == "0,0,0" and middle != "0,0,0", got
    world.answer("Stop")
    stopped = time.monotonic()
    world.line("stopped")
    assert time.monotonic() - stopped < 2


@pytest.mark.parametrize("plan", ["stop", "end service"])
def test_the_app_ends_it(desk, plan):
    world = World(desk, plan)
    world.answer("Share")
    world.line("picture 1 ", 60)
    world.line("stopped")


def test_a_no_gives_nothing(desk):
    world = World(desk, "watch")
    world.answer("Don’t share")
    world.line("refused")
    assert "share started" not in world.said()


def test_no_share_without_the_service(desk):
    world = World(desk, "no service")
    world.answer("Share")
    assert "FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION" in world.line("not allowed: ")
