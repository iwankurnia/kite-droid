"""`kite-droidd`'s windows on the hidden desktop, with a made-up app in them: what the app hears of the
mouse, the wheel, the keyboard and the window's size, and that its pixels are shown as they are."""

import itertools
import json
import shutil
import time
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import SCREEN, Desk, in_container, wait_for
from person import Person

pytestmark = pytest.mark.skipif(
    not (in_container() and shutil.which("sway")),
    reason="the desktop is in its own container: tools/kd test",
)

HOST = Path(__file__).resolve().parents[2] / "host"
MADE_UP = Path(__file__).with_name("made_up_app.py")


class Heard:
    """The lines the app has printed, one message each."""

    def __init__(self, desk: Desk):
        self.desk = desk
        self.read = 0

    def all(self) -> list[dict]:
        return [json.loads(line) for line in self.desk.log("app").splitlines() if line.startswith("{")]

    def new(self) -> list[dict]:
        said = self.all()
        new, self.read = said[self.read :], len(said)
        return new

    def wait(self, what: str, fits) -> dict:
        return wait_for(lambda: next((one for one in reversed(self.all()) if fits(one)), None), what)


@pytest.fixture
def desk(request):
    mode = getattr(request, "param", "")
    with Desk() as it:
        socket = it.folder / "app.sock"
        helper = ["env", f"PYTHONPATH={HOST}", "python3", "-m", "kitedroid.daemon"]
        it.start([*helper, "--app", str(socket), "org.kitedroid.MadeUp", "Made up"], name="helper")
        wait_for(socket.exists, "the helper's socket")
        it.start(["python3", str(MADE_UP), str(socket), mode], name="app")
        try:
            yield it
        finally:
            print(it.log("helper"), it.log("app")[-3000:])


def pixels_are_the_apps_own(desk: Desk) -> bool:
    """In the middle of the screen, black and white by turns, pixel for pixel."""
    _, size, _, data = desk.run(["grim", "-t", "ppm", "-o", SCREEN, "-"]).split(b"\n", 3)
    width, height = map(int, size.split())
    for y in (height // 2, height // 2 + 1):
        row = data[3 * (y * width + width // 2 - 20) : 3 * (y * width + width // 2 + 20)]
        greys = row[::3]
        if set(greys) != {0, 255} or any(a == b for a, b in itertools.pairwise(greys)):
            return False
    return True


def test_the_app_hears_what_is_done_to_its_window(desk):
    heard, you = Heard(desk), Person(desk)
    welcome = heard.wait("the hello's answer", lambda one: one.get("id") == 1)
    assert welcome["ok"] and welcome["density"] == 160
    heard.wait("the first frame", lambda one: one.get("ev") == "frame")
    assert desk.windows() == ["Made up"]
    wait_for(lambda: pixels_are_the_apps_own(desk), "the app's pixels on the screen")
    width, height = next(
        ([one["w"], one["h"]] for one in reversed(heard.all()) if one.get("ev") == "configure"),
        welcome["size"],
    )
    bar = desk.height - height
    assert width == desk.width and 0 <= bar < 100

    heard.new()
    you.press(600, 400)

    # Without a button down it is a hover, and the mouse gets to its place that way first.
    def pressed() -> list[dict]:
        return [one for one in heard.all() if one.get("ev") == "touch" and one["action"] not in (7, 10)]

    touches = wait_for(lambda: pressed()[1:], "a press")
    assert any(one.get("action") == 7 for one in heard.all() if one.get("ev") == "touch")
    down, up = pressed()[:2]
    assert (down["action"], up["action"], down["source"], down["button"]) == (0, 1, "mouse", 1), touches
    assert abs(down["points"][0]["x"] - 600) <= 1 and abs(down["points"][0]["y"] - (400 - bar)) <= 1

    heard.new()
    you.drag(600, 400, 700, 450, steps=5)
    heard.wait("the drag's end", lambda one: one.get("action") == 1 and one["points"][0]["x"] > 690)
    actions = [one["action"] for one in heard.new() if one.get("ev") == "touch"]
    assert actions[0] == 0 and actions[-1] == 1 and actions.count(2) >= 3

    desk.pointer.wheel(1)
    turned = heard.wait("the wheel", lambda one: one.get("ev") == "scroll")
    assert turned["dy"] > 0 and turned["dx"] == 0 and not turned["smooth"]

    heard.new()
    you.type("Grüße 你好")
    wait_for(
        lambda: "".join(one["text"] for one in heard.all() if one.get("ev") == "text") == "Grüße 你好",
        "the text",
    )
    you.key("Left")
    heard.wait("the arrow", lambda one: one.get("code") == 21 and not one["down"])
    desk.run(["wtype", "-M", "ctrl", "-k", "a", "-m", "ctrl"])
    held = heard.wait("select all", lambda one: one.get("code") == 29 and one["down"])
    assert held["meta"] == 0x1000
    you.key("Escape")
    heard.wait("back", lambda one: one.get("ev") == "back")


@pytest.mark.parametrize("scale", [1.25, 2])
def test_a_new_scale_gives_the_size_in_real_pixels(desk, scale):
    heard = Heard(desk)
    heard.wait("the first frame", lambda one: one.get("ev") == "frame")
    desk.run(["swaymsg", "output", SCREEN, "scale", str(scale)])
    now = heard.wait("the new size", lambda one: one.get("density") == round(160 * scale))
    time.sleep(0.5)  # T78: the desktop may resize once more after the scale
    now = heard.wait("the new size", lambda one: one.get("density") == round(160 * scale))
    assert now["w"] == desk.width and desk.height - 100 * scale < now["h"] <= desk.height
    wait_for(lambda: pixels_are_the_apps_own(desk), "the app's pixels on the screen, unblurred")
    heard.wait("an old buffer back", lambda one: one.get("ev") == "released")


@pytest.mark.parametrize("desk", ["unbuffer"], indirect=True)
def test_a_waiting_picture_keeps_its_buffers(desk):
    wait_for(lambda: pixels_are_the_apps_own(desk), "the picture that was waited for")
    assert "Traceback" not in desk.log("helper")


@pytest.mark.parametrize("desk", ["overtaken"], indirect=True)
def test_an_overtaken_buffer_goes_back_once(desk):
    heard = Heard(desk)
    wait_for(lambda: pixels_are_the_apps_own(desk), "the newer picture")
    heard.wait("the overtaken buffer", lambda one: one.get("ev") == "released" and one["buf"] == 1)
    time.sleep(0.5)
    assert [one["buf"] for one in heard.all() if one.get("ev") == "released"] == [1]
    assert "Traceback" not in desk.log("helper")


@pytest.mark.parametrize("desk", ["twice"], indirect=True)
def test_a_buffer_comes_back_although_nothing_more_is_drawn(desk):
    """The picture that is shown does not. Without a chip GTK is quick to drop a texture; that a buffer comes
    back when it is not (T100) is what test_surfaces.py needs to pass."""
    heard = Heard(desk)
    back = heard.wait("the first buffer", lambda one: one.get("ev") == "released")
    assert (back["buf"], back["seq"]) == (1, 2)
    time.sleep(0.5)
    said = heard.all()
    assert sum(one.get("ev") == "released" for one in said) == 1, "the picture that is shown was given back"
    assert said.index(back) > [one.get("ev") for one in said].index("frame")


@pytest.mark.parametrize("desk", ["refused"], indirect=True)
def test_an_app_whose_buffer_is_refused_is_closed(desk):
    wait_for(lambda: "closed" in desk.log("app").splitlines(), "the connection to close")
    assert "GTK does not take the buffer" in desk.log("helper")
