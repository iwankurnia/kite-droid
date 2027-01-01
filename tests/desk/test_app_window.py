"""Real Android apps in windows on the hidden desktop: what is done to the window reaches the app, what it
draws is on the screen, and it does nothing while nothing changes."""

import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import time
import tomllib
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import RENDER_NODE, SCREEN, Desk, in_container, wait_for
from person import Person

ROOT = Path(__file__).resolve().parents[2]
HELLO = ROOT / "build/tests/hello.apk"
HELLO_ID = "org.kitedroid.hello"
# Longer than the ten seconds of a desktop's own program: a whole Android app starts.
START = 40
# A notice the app opens over its first screen and only its button closes, which covers the words.
NOTICES = {"org.schabi.newpipe": ("Keep Android Open", "OK")}

pytestmark = pytest.mark.skipif(
    not (
        in_container()
        and shutil.which("sway")
        and Path("/system/bin/app_process64").exists()
        and HELLO.exists()
    ),
    reason="needs the desktop's container with Android in it, and tools/kd build: tools/kd test",
)


def open_app(desk: Desk, app: str, apk: Path, title: str) -> int:
    """Starts the helper and the app in its box, and gives the process number of the box's starter."""
    link = desk.folder / "app.sock"
    helper = ["env", f"PYTHONPATH={ROOT / 'host'}", "python3", "-m", "kitedroid.daemon"]
    desk.start([*helper, "--app", str(link), "org.kitedroid.App", title], name="helper")
    wait_for(link.exists, "the helper's socket")
    return start_app(desk, app, apk, link)


def start_app(desk: Desk, app: str, apk: Path, link: Path) -> int:
    given = [f"{name}={os.environ[name]}" for name in ("KD_PREPARED", "KD_NATIVE", "CLASSPATH")]
    start = ["python3", "tools/boxed.py", "--level", "I", "--package", str(apk), "--link", str(link), app]
    desk.start(
        ["env", *given, *start, "org.kitedroid.Main", "--app", "@app"],
        name="app",
        cwd=ROOT,
    )
    return desk.pid_of("app")


def family(pid: int) -> list[int]:
    """The process and all that it started."""
    found = [pid]
    try:
        tasks = list(Path(f"/proc/{pid}/task").iterdir())
    except (FileNotFoundError, ProcessLookupError):
        # It has ended since its parent named it.
        return found
    for task in tasks:
        try:
            children = (task / "children").read_text().split()
        except (FileNotFoundError, ProcessLookupError):
            # The thread has ended since it was listed.
            continue
        for child in children:
            found += family(int(child))
    return found


def spent(pid: int) -> tuple[float, int]:
    """Processor seconds and times it went to sleep, over all threads."""
    seconds, sleeps = 0.0, 0
    for task in Path(f"/proc/{pid}/task").iterdir():
        fields = (task / "stat").read_text().rsplit(")", 1)[1].split()
        seconds += (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
        for line in (task / "status").read_text().splitlines():
            if line.startswith("voluntary_ctxt_switches"):
                sleeps += int(line.split()[1])
    return seconds, sleeps


@pytest.fixture
def desk():
    with Desk(gpu=RENDER_NODE.exists()) as it:
        try:
            yield it
        finally:
            print(it.log("helper")[-3000:], it.log("app")[-6000:])


@pytest.fixture
def phone_desk():
    """A screen of a phone's size and sharpness: the app's window fills it, and small words are read."""
    with Desk(gpu=RENDER_NODE.exists(), size=(720, 1280)) as it:
        it.run(["swaymsg", "output", SCREEN, "scale", "2"])
        try:
            yield it
        finally:
            print(it.log("helper")[-3000:], it.log("app")[-6000:])


def shows(you: Person, text: str, timeout: float = START) -> tuple[int, int]:
    return you.find_text(text, timeout)


def words_read(you: Person) -> str:
    return " / ".join(" ".join(word for word, _, _ in line) for line in you.read()).casefold()


def said(desk: Desk, text: str) -> None:
    wait_for(lambda: f"field: [{text}]" in desk.log("app"), f"the field to hold '{text}'")


def test_the_test_app_is_used_in_a_window(desk):
    you = Person(desk)
    pid = open_app(desk, HELLO_ID, HELLO, "Hello")
    wait_for_words(desk, ["Hello from kite-droid"])

    # Nothing is done: nothing runs. The first seconds belong to the start.
    time.sleep(5)
    processes = [*family(pid), desk.pid_of("helper")]
    before = [spent(one) for one in processes]
    time.sleep(10)
    after = [spent(one) for one in processes]
    seconds = sum(a[0] - b[0] for a, b in zip(after, before, strict=True))
    sleeps = sum(a[1] - b[1] for a, b in zip(after, before, strict=True))
    print(f"standing still for 10 s: {seconds:.3f} s of processor, woken {sleeps} times")
    assert seconds < 0.01 and sleeps < 20

    you.press(*shows(you, "Press me"))
    shows(you, "You pressed it")

    you.press(*shows(you, "Open menu"))
    shows(you, "A menu item")
    you.press(desk.width - 20, desk.height - 20)
    wait_for(lambda: "menu item" not in words_read(you), "the menu to close")

    you.press(*shows(you, "Write here"))
    you.type("Grüße 你好")
    said(desk, "Grüße 你好")
    desk.run(["wtype", "-M", "ctrl", "-k", "a", "-m", "ctrl"])
    you.key("BackSpace")
    said(desk, "")
    you.type("Typed again")
    wait_for_words(desk, ["Typed again"])

    desk.run(["swaymsg", "output", SCREEN, "scale", "1.25"])
    time.sleep(1)
    shows(you, "You pressed it")

    for command in ("floating enable", "resize set width 500 px height 600 px", "move position center"):
        desk.run(["swaymsg", f'[app_id="org.kitedroid.App"] {command}'])
    wait_for_words(desk, ["You pressed it", "Typed again"])


def numbers(desk: Desk, word: str) -> list[int]:
    return [int(one) for one in re.findall(rf"hello: {word} (\d+)", desk.log("app"))]


def test_a_hidden_window_stops_drawing_and_goes_on_running(desk):
    you = Person(desk)
    open_app(desk, HELLO_ID, HELLO, "Hello")
    you.press(*shows(you, "Start counting"))
    wait_for(lambda: len(numbers(desk, "drew")) > 5, "the count to be drawn")

    window = '[app_id="org.kitedroid.App"]'
    desk.run(["swaymsg", f"{window} move container to workspace 2"])
    time.sleep(1)  # what was on its way
    drawn, ticked = len(numbers(desk, "drew")), len(numbers(desk, "tick"))
    time.sleep(3)
    assert len(numbers(desk, "drew")) - drawn <= 1
    assert len(numbers(desk, "tick")) - ticked >= 10

    desk.run(["swaymsg", f"{window} move container to workspace 1"])
    now = numbers(desk, "tick")[-1]
    wait_for(lambda: numbers(desk, "drew")[-1] > now + 5, "drawing again")


class MadeUpDesktop:
    """The desktop's side of the link, for what the test desktop cannot do: it has no touch."""

    def __init__(self, path: Path) -> None:
        self.listener = socket.socket(socket.AF_UNIX)
        self.listener.bind(str(path))
        self.listener.listen()
        self.listener.settimeout(START)
        self.line = b""

    def accept(self) -> None:
        self.app, _ = self.listener.accept()
        self.app.settimeout(START)

    def send(self, **message: object) -> None:
        self.app.sendall(json.dumps(message).encode() + b"\n")

    def hear(self) -> dict:
        while b"\n" not in self.line:
            part, files, _, _ = socket.recv_fds(self.app, 65536, 16)
            for file in files:
                os.close(file)
            assert part, "the app has gone"
            self.line += part
        line, self.line = self.line.split(b"\n", 1)
        return json.loads(line)

    def show(self) -> None:
        """Answers until a picture has been presented and painted."""
        while True:
            message = self.hear()
            if message.get("ev") == "present":
                self.send(ev="frame", time=time.monotonic_ns(), interval=16_666_667)
                if message["layers"]:
                    return

    def fingers(self, action: int, changed: int, *places: tuple[int, int]) -> None:
        points = [{"id": number, "x": x, "y": y} for number, (x, y) in enumerate(places)]
        self.send(ev="touch", action=action, changed=changed, points=points)
        time.sleep(0.02)


def test_two_fingers_pinch(desk):
    other = MadeUpDesktop(desk.folder / "app.sock")
    start_app(desk, HELLO_ID, HELLO, desk.folder / "app.sock")
    other.accept()
    hello = other.hear()
    other.send(id=hello["id"], ok=True, version=1, features=[], density=160, size=[360, 640])
    other.send(ev="configure", w=360, h=640, density=160, focused=True)
    other.show()
    down, move, up, second_down, second_up = 0, 2, 1, 5, 6
    other.fingers(down, 0, (150, 400))
    other.fingers(second_down, 1, (150, 400), (210, 400))
    for step in range(1, 11):
        other.fingers(move, 0, (150 - 10 * step, 400), (210 + 10 * step, 400))
    other.fingers(second_up, 1, (50, 400), (310, 400))
    other.fingers(up, 0, (50, 400))
    wait_for(lambda: "pinched: 2" in desk.log("app"), "the app to see the pinch")


def wait_for_words(desk: Desk, words: list[str]) -> None:
    """Looks until all of them are on the screen, without waiting for it to stand still, which an app may
    never do. Read as test_first_screen reads a picture, as words scattered anywhere and as one block, and
    as tesseract reads by default, which is the one that finds words on a filled button."""
    deadline = time.monotonic() + START
    while True:
        picture = desk.run(["grim", "-t", "ppm", "-o", SCREEN, "-s", "2", "-"])
        readings = []
        for mode in ("11", "6", "3"):
            command = ["tesseract", "stdin", "stdout", "--psm", mode]
            done = subprocess.run(command, input=picture, capture_output=True, check=True, timeout=60)
            readings.append(" ".join(done.stdout.decode().split()).casefold())
        missing = [word for word in words if not any(word.casefold() in one for one in readings)]
        if not missing:
            return
        if time.monotonic() > deadline:
            raise LookupError(f"not on the screen after {START} s: {missing}; read: {readings}")
        time.sleep(1)


def known_apps() -> list[dict]:
    with (ROOT / "tests/apps/known.toml").open("rb") as file:
        return tomllib.load(file)["app"]


def package_of(app: dict) -> Path:
    spec = importlib.util.spec_from_file_location("kd_fetch_apps", ROOT / "tests/apps/fetch.py")
    fetch = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fetch)
    return fetch.package_file(app, ROOT / "cache/apps")


@pytest.mark.parametrize("app", [one for one in known_apps() if "for" not in one], ids=lambda app: app["id"])
def test_a_real_app_opens_a_window_with_its_words(phone_desk, app):
    desk = phone_desk
    apk = package_of(app)
    if not apk.exists():
        pytest.skip("not fetched: tests/apps/fetch.py")
    if app.get("fails"):
        pytest.xfail(app["fails"])
    open_app(desk, app["id"], apk, app["name"])
    if app["id"] in NOTICES:
        notice, button = NOTICES[app["id"]]
        wait_for_words(desk, [notice])
        you = Person(desk)
        you.press(*you.find_text(button))
    wait_for_words(desk, app["words"])
