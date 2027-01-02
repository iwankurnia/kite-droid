"""An app's cameras, by both of Android's interfaces, in its box: a made-up camera's colours on the screen and
in the app's own bytes, and when the camera is closed (M6.2, docs/camera.md)."""

import os
import re
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import RENDER_NODE, Desk, DeskError, in_container, wait_for
from person import Person
from pictures import BARS, MadeUpCamera, bars, code
from test_app_window import HELLO, ROOT, known_apps, package_of
from test_launch import Home, box_processes

sys.path.insert(0, str(ROOT / "host"))
from kitedroid.door.camera import kinds

APP_FILE = ROOT / "build/tests/lens.apk"
APP = "org.kitedroid.lens"
WAYS = (("nv12", 1280, 720, 30), ("mjpg", 1920, 1080, 30))
# Of 255: a JPEG, a colour change or two and a resize lie between what is filmed and what is seen.
NEAR = 14
TICKS = os.sysconf("SC_CLK_TCK")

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
    def __init__(self, desk: Desk, package: Path = APP_FILE, app: str = APP, draw: Callable = bars):
        self.desk, self.you, self.app = desk, Person(desk), app
        folder = desk.folder / "person"
        folder.mkdir()
        self.camera = MadeUpCamera(desk, WAYS, draw)
        self.home = Home(folder, desk)
        self.home.install(package)
        self.log = folder / "state/kite-droid/logs" / f"{app}.log"
        self.own = self.home.library.folder(app) / "data/user"
        self.home.start_helper()

    def allow(self, answer: str = "on") -> None:
        self.desk.run(["kite-droid", "settings", "camera", answer, "--app", self.app])

    def start(self, plan: str) -> None:
        self.own.mkdir(parents=True, exist_ok=True)
        (self.own / "plan").write_text(plan)
        self.home.open_entry(APP)

    def said(self) -> str:
        return self.log.read_text(errors="replace") if self.log.exists() else ""

    def line(self, words: str, timeout: float = 40) -> str:
        """The rest of the app's line that begins so."""
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            if found := re.search(rf"lens: lens {words}(.*)", self.said()):
                return found[1].strip()
            if "lens: lens failed" in self.said() or re.search(r"KD-CRASH| lost [1-9]\d\d", self.said()):
                break
            time.sleep(0.2)
        raise AssertionError(f"no '{words}':\n{self.said()[-6000:]}")

    def screen(self) -> list[tuple[int, ...]]:
        """The colours in the middle of eight fields beside each other, over the window's width."""
        picture = self.you.picture()
        row = picture.height // 2 * picture.width
        spots = [(row + (2 * i + 1) * picture.width // 16) * 3 for i in range(8)]
        return [tuple(picture.pixels[spot : spot + 3]) for spot in spots]

    def shows(self, wanted) -> None:
        try:
            wait_for(lambda: same(self.screen(), wanted), "the camera's picture on the screen")
        except DeskError as error:
            raise AssertionError(f"{error}; it shows {self.screen()}") from error


def same(seen: list[tuple[int, ...]], wanted, near: int = NEAR) -> bool:
    return all(abs(a - b) <= near for one, two in zip(seen, wanted, strict=True) for a, b in zip(one, two))


def colours(words: str) -> list[tuple[int, ...]]:
    return [tuple(map(int, one.split(","))) for one in words.split()[-8:]]


def spent(processes: list[int]) -> float:
    """Seconds of processor time."""
    total = 0
    for one in processes:
        fields = Path(f"/proc/{one}/stat").read_text().rsplit(")", 1)[1].split()
        total += int(fields[11]) + int(fields[12])
    return total / TICKS


@pytest.fixture
def world():
    with Desk(gpu=RENDER_NODE.exists()) as desk:
        it = World(desk)
        try:
            yield it
        finally:
            print("== helper", desk.log("helper")[-4000:])
            print("== app", it.said()[-5000:])


def test_camera2_shows_gives_pixels_takes_a_photo_and_zooms(world):
    world.allow()
    world.start("all")
    assert world.line("camera ").startswith("0 of 1 facing 0 flash false largest 1920x1080")
    got = world.line("pixels ")
    assert got.startswith("640x360") and same(colours(got), BARS), got
    got = world.line("photo ")
    assert re.match(r"\d+ 1920x1080 ", got) and same(colours(got), BARS), got
    # Twice as near: each of the four bars in the middle fills two fields.
    got = world.line("zoomed ")
    near = [bar for bar in BARS[2:6] for _ in range(2)]
    assert same(colours(got), near), got
    world.line("done")
    assert world.camera.films()
    # One that looks at the person is a mirror on the screen.
    world.shows(near[::-1])


def clock() -> float:
    """How fast the processors run now, as a part of their highest speed; 0.5 where the computer does not
    say."""
    known = [
        int((folder / "scaling_cur_freq").read_text()) / int((folder / "cpuinfo_max_freq").read_text())
        for folder in Path("/sys/devices/system/cpu").glob("cpu[0-9]*/cpufreq")
    ]
    return sum(known) / len(known) if known else 0.5


def test_the_preview_costs_little_and_ends_with_the_window(world):
    world.allow()
    world.start("preview")
    world.line("shots 30")
    world.shows(BARS[::-1])
    helper = [world.desk.pid_of("helper")]
    before, began = (spent(box_processes(world.desk, APP)), spent(helper)), time.monotonic()
    clocks = []
    for _ in range(16):
        time.sleep(0.5)
        clocks.append(clock())
    wall = time.monotonic() - began
    after = spent(box_processes(world.desk, APP)), spent(helper)
    app, desktop = [(b - a) / wall * 100 for a, b in zip(before, after, strict=True)]
    # The same work is twice the share of a core at half the clock, and a laptop with little to do runs
    # slowly: what is held to the limit is the share at half the processor's highest clock.
    speed = sum(clocks) / len(clocks)
    even = (app + desktop) * speed / 0.5
    print(
        f"720p preview: app {app:.1f} % and helper {desktop:.1f} % of one core at {speed:.0%} of its highest "
        f"clock, {even:.1f} % at half of it"
    )
    # 15 is the aim, and 13 to 15 was measured on a quiet laptop, 16 beside other work (MEASUREMENTS.md).
    if RENDER_NODE.exists():
        assert even < 20
    world.desk.run(["swaymsg", '[title="^Lens$"] kill'])
    closed = time.monotonic()
    wait_for(lambda: not world.camera.films(), "the camera to be closed")
    assert time.monotonic() - closed < 1.5


def test_no_is_an_exception_and_films_nothing(world):
    world.start("all")
    with pytest.raises(AssertionError, match="SecurityException"):
        world.line("opened", 30)
    assert not world.camera.films()


def test_the_old_camera_and_the_recorder(world):
    world.allow()
    world.start("old")
    assert world.line("old ") == "1 facing 1 focus fixed flash null"
    got = world.line("frame ")
    assert got.startswith(f"{640 * 360 * 3 // 2} ") and same(colours(got), BARS), got
    world.line("shutter")
    got = world.line("photo ")
    assert re.match(r"\d+ 1920x1080 ", got) and same(colours(got), BARS), got
    if not RENDER_NODE.exists():
        # Only the chip encodes films; the app hears it as Android says it.
        with pytest.raises(AssertionError, match="IllegalStateException: no encoder for video/avc"):
            world.line("film ")
        return
    got = world.line("film ")
    assert int(got.split()[0]) > 1000 and " 1280x720 " in got and same(colours(got), BARS, 20), got
    world.shows(BARS[::-1])


def test_a_camera_that_is_pulled_out(world):
    world.allow()
    world.start("preview")
    world.line("shots 30")
    world.camera.unplug()
    world.line("disconnected", 15)


def test_permission_taken_back_closes_the_camera(world):
    world.allow()
    world.start("preview")
    world.line("shots 30")
    world.allow("off")
    began = time.monotonic()
    wait_for(lambda: not world.camera.films(), "the camera to be closed")
    assert time.monotonic() - began < 1.5
    # The app hears it as Android says it: the camera is gone.
    world.line("(?:disconnected|error)", 15)


def test_an_app_that_keeps_its_pictures_and_is_killed(world):
    world.allow()
    world.start("greedy")
    world.line("shots 90")
    world.shows(BARS[::-1])
    for one in box_processes(world.desk, APP):
        os.kill(one, signal.SIGKILL)
    wait_for(lambda: not world.camera.films(), "the camera to be closed")
    assert world.desk.pid_of("helper"), "the helper goes on"


def test_the_kinds_of_camera_a_computer_has(tmp_path):
    def add(name: str, index: str, removable: str | None) -> None:
        port = tmp_path / f"bus-{name}"
        (port / "interface").mkdir(parents=True)
        if removable:
            (port / "removable").write_text(removable + "\n")
        device = tmp_path / "devices" / name
        device.mkdir(parents=True)
        (device / "index").write_text(index + "\n")
        (device / "device").symlink_to(port / "interface")

    assert kinds(tmp_path / "devices") == []
    add("video0", "0", "fixed")
    add("video1", "1", "removable")
    assert kinds(tmp_path / "devices") == ["front"]
    add("video2", "0", "removable")
    add("video3", "0", None)
    assert kinds(tmp_path / "devices") == ["external", "front"]


# --- two strangers' apps, from F-Droid (tests/apps/fetch.py) ---

SAYS = "KITE DROID 2027"
# That text as a QR code.
CODE = [
    "#######.#.....#######",
    "#.....#.#.#.#.#.....#",
    "#.###.#.#..#..#.###.#",
    "#.###.#.##.#..#.###.#",
    "#.###.#.#...#.#.###.#",
    "#.....#....##.#.....#",
    "#######.#.#.#.#######",
    "........#####........",
    ".##.#.##..##..#.#####",
    "..###...#.######.####",
    "..###.#...###..#...##",
    "###.##.##.#.#.#.#....",
    "..#.#.##...#..###.#..",
    "........#...##..#.#.#",
    "#######.##.##.#.##...",
    "#.....#..###.#..###.#",
    "#.###.#.##.#..#..####",
    "#.###.#....#.##.####.",
    "#.###.#.#...#.#...#.#",
    "#.....#.####...##..##",
    "#######...#.##.##...#",
]


def opened(desk: Desk, name: str, draw) -> World:
    app = next(one for one in known_apps() if one["name"] == name)
    package = package_of(app)
    if not package.exists():
        pytest.skip("not fetched: tests/apps/fetch.py")
    world = World(desk, package, app["id"], draw)
    world.allow()
    world.home.open_entry(app["id"])
    return world


@pytest.fixture
def desk():
    with Desk(gpu=RENDER_NODE.exists()) as it:
        yield it
        print("== helper", it.log("helper")[-3000:])
        for log in it.folder.glob("person/state/kite-droid/logs/*.log"):
            print("==", log.name, log.read_text(errors="replace")[-8000:])


def pixel(world: World, x: int, y: int) -> tuple[int, ...]:
    picture = world.you.picture()
    return tuple(picture.pixels[(y * picture.width + x) * 3 :][:3])


def pixels(photo: Path) -> tuple[str, bytes]:
    """Its size and its pixels."""
    script = (
        "import sys; from gi.repository import GdkPixbuf as G; p = G.Pixbuf.new_from_file(sys.argv[1]);"
        "print(p.get_width(), p.get_height(), p.get_rowstride(), p.get_n_channels(), flush=True);"
        "sys.stdout.buffer.write(p.get_pixels())"
    )
    done = subprocess.run(["python3", "-c", script, str(photo)], capture_output=True, check=True)
    size, _, data = done.stdout.partition(b"\n")
    return size.decode(), data


def test_open_camera_takes_a_photo(desk):
    world = opened(desk, "Open Camera", bars)
    # Its welcome, whose words have too little contrast for the reader of the screen. It darkens the picture.
    wait_for(lambda: pixel(world, 700, 320) == (66, 66, 66), "the welcome")
    world.you.press(996, 466)
    # The eighth field's middle lies under the button.
    wait_for(lambda: same(world.screen()[:7], BARS[:0:-1]), "the camera's picture on the screen")
    # The round button, which has no words.
    world.you.press(1230, 400)
    found = lambda: [one for one in desk.folder.rglob("IMG_*.jpg") if one.stat().st_size]
    photo = wait_for(found, "the photo")[0]
    size, data = pixels(photo)
    width, height, row, channels = map(int, size.split())
    assert (width, height) == (1920, 1080), photo
    spots = [height // 2 * row + (2 * i + 1) * width // 16 * channels for i in range(8)]
    assert same([tuple(data[spot : spot + 3]) for spot in spots], BARS)


def test_binary_eye_reads_a_code(desk):
    world = opened(desk, "Binary Eye", lambda width, height: code(width, height, CODE))
    world.you.find_text(SAYS, 30)
