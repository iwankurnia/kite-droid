"""Android's parts made on the person's computer (setup.py): once, anew after an update, and whole or not at
all whatever stops it. Then the window for what takes long."""

import contextlib
import errno
import fcntl
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

# Before the imports below: this file may be the first that a container reads.
sys.path[:0] = [str(Path(__file__).resolve().parents[2] / name) for name in ("host", "tools")]
import boxed
import test_launch
from desk import wait_for
from kitedroid import cli, fetch, icons, images, paths, progress, setup, toolbox
from test_launch import APP, HELLO, ROOT, Home, app_ids, box_processes, desk  # noqa: F401

pytestmark = test_launch.pytestmark

# Makes the parts in a process of its own, which can be killed. `{at}` names a moment at which it kills
# itself, after a function of setup's.
MAKE = """
import os, signal, sys
sys.path[:0] = [{host!r}, {tools!r}]
import boxed
from kitedroid import paths, setup
if "{at}":
    real = getattr(setup, "{at}")
    def and_die(*words):
        real(*words)
        os.kill(os.getpid(), signal.SIGKILL)
    setattr(setup, "{at}", and_die)
setup.ensure(paths.find(), change=boxed.for_a_container)
"""


class Computer:
    """A person's folders with Android's parts and nothing made of them yet."""

    def __init__(self, folder: Path) -> None:
        self.data = folder / "data"
        android = self.data / "kite-droid/android"
        android.mkdir(parents=True)
        for name, place in (
            ("system", "/system"),
            ("apex", "/apex"),
            ("kite-droid.jar", os.environ["CLASSPATH"]),
            ("native", os.environ["KD_NATIVE"]),
        ):
            (android / name).symlink_to(place)
        self.environment = {"HOME": str(folder), "XDG_DATA_HOME": str(self.data)}
        self.where = paths.find(self.environment)
        self.made = setup.made(self.where)

    def make(self, progress=lambda *_: None, cancel=None) -> toolbox.Parts:
        return setup.ensure(self.where, progress, cancel, boxed.for_a_container)

    def process(self, at: str = "") -> subprocess.Popen:
        words = MAKE.format(host=str(ROOT / "host"), tools=str(ROOT / "tools"), at=at)
        return subprocess.Popen(
            [sys.executable, "-c", words], env={**os.environ, **self.environment}, stderr=subprocess.DEVNULL
        )

    def folders(self) -> list[str]:
        return sorted(one.name for one in self.made.iterdir() if one.is_dir())


@pytest.fixture
def computer(tmp_path) -> Computer:
    return Computer(tmp_path)


def updated(monkeypatch) -> None:
    """As after an update: something that the made files depend on is different."""
    monkeypatch.setattr(setup, "SOURCES", (*setup.SOURCES, "start.sh"))


def test_the_first_start_makes_the_parts_and_the_second_nothing(computer):
    assert setup.ready(computer.where) is None
    steps = []
    parts = computer.make(lambda step, total, what: steps.append(step))
    assert steps == [0, 1, 2]
    assert parts.version == setup.version(computer.where)
    before = (parts.prepared / "boot/x86_64/boot.oat").stat()

    again = computer.make(lambda *_: pytest.fail("made a second time"))
    assert again == parts == setup.ready(computer.where)
    assert (parts.prepared / "boot/x86_64/boot.oat").stat() == before


# Seconds after the start, and the moments around the rename.
@pytest.mark.parametrize("moment", [0.1, 0.3, 1.0, 2.0, 3.0, "_check", "sync_tree", "sync"])
def test_killed_at_any_moment_it_is_made_cleanly_anew(computer, moment):
    running = computer.process("" if isinstance(moment, float) else moment)
    if isinstance(moment, float):
        time.sleep(moment)
        running.kill()
    running.wait(timeout=60)
    key = setup.version(computer.where)
    # Whole or not there (`ready` looks). `sync` follows the rename, the other two come before it.
    if not isinstance(moment, float):
        assert (setup.ready(computer.where) is not None) == (moment == "sync")

    computer.make()
    assert computer.folders() == [key]
    assert setup.ready(computer.where)


def test_a_part_that_has_been_cut_short_is_made_again(computer):
    image = computer.make().prepared / "boot/x86_64/boot.oat"
    size = image.stat().st_size
    image.chmod(0o600)
    os.truncate(image, 100)
    assert setup.ready(computer.where) is None
    computer.make()
    assert image.stat().st_size == size


@pytest.mark.parametrize("after", [0.0, 0.5, 2.0])
def test_cancelled_it_leaves_nothing(computer, after):
    cancel = toolbox.Cancel()

    def told(step, *_):
        if step == (2 if after else 0):
            timer = threading.Timer(after, cancel)
            timer.start()

    with pytest.raises(toolbox.Cancelled):
        computer.make(told, cancel)
    assert computer.folders() == []


def test_a_full_disk_is_said_and_leaves_nothing(computer, monkeypatch):
    def full(*_):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(setup, "sync_tree", full)
    with pytest.raises(paths.Problem, match="not enough room"):
        computer.make()
    assert computer.folders() == []


def test_a_disk_that_is_really_too_small_is_said():
    """/tiny holds 12 MB (tools/kd)."""
    with tempfile.TemporaryDirectory(dir="/tiny") as folder:
        small = Computer(Path(folder))
        with pytest.raises(toolbox.Problem, match="not enough room"):
            small.make()
        assert not small.folders()


def test_parts_that_go_while_an_app_takes_hold_are_not_used(computer, monkeypatch):
    parts = computer.make()
    real = fcntl.flock

    def removed_first(file, how):
        setup.erase(parts.prepared)
        real(file, how)

    with monkeypatch.context() as changed:
        changed.setattr(setup.fcntl, "flock", removed_first)
        with pytest.raises(toolbox.Problem, match="Start the app again"):
            setup.hold(parts)
    with pytest.raises(toolbox.Problem, match="Start the app again"):
        setup.hold(parts)


def test_two_at_once_make_one(computer):
    first, second = computer.process(), computer.process()
    assert (first.wait(timeout=90), second.wait(timeout=90)) == (0, 0)
    assert computer.folders() == [setup.version(computer.where)]


def test_after_an_update_the_old_parts_stay_while_they_are_held(computer, monkeypatch):
    old = computer.make()
    held = setup.hold(old)
    updated(monkeypatch)
    assert setup.ready(computer.where) is None
    new = computer.make()
    assert new.version != old.version and old.prepared.is_dir()

    os.close(held)
    assert setup.ready(computer.where)
    assert computer.folders() == [new.version]


@pytest.fixture
def installed(tmp_path, desk, monkeypatch) -> Home:  # noqa: F811
    """A person with the parts made here and the small test app installed."""
    home = Home(tmp_path, desk)
    (home.data / "kite-droid/android/prepared").unlink()
    for name, value in (("HOME", tmp_path), ("XDG_DATA_HOME", home.data)):
        monkeypatch.setenv(name, str(value))
    home.parts = setup.ensure(paths.find(), change=boxed.for_a_container)
    home.install(HELLO)
    # The command's window is tried below; here nothing is to be drawn.
    monkeypatch.setattr(progress, "_gtk", lambda: None)
    return home


def test_an_app_starts_on_the_parts_that_were_made_here(desk, installed):  # noqa: F811
    installed.start_helper()
    installed.open_entry(APP)
    wait_for(lambda: icons.name_of(APP) in app_ids(desk), "the app's window")
    assert box_processes(desk, APP)
    assert (installed.library.folder(APP) / "data/shaders").is_dir()


def test_after_an_update_the_app_is_prepared_again_with_its_data(installed, monkeypatch):
    kept = installed.library.folder(APP) / "data/user"
    kept.mkdir(parents=True, exist_ok=True)
    (kept / "mine").write_text("kept")
    updated(monkeypatch)
    assert cli.make_ready(paths.find(), installed.library, APP, boxed.for_a_container)
    assert installed.library.info(APP)["android"] == setup.version(paths.find())
    assert (kept / "mine").read_text() == "kept"


def test_an_app_that_cannot_be_prepared_again_says_so_and_stays(installed, monkeypatch):
    version = installed.library.current(APP)

    def fail(*_):
        raise paths.Problem("the compiler failed.")

    updated(monkeypatch)
    monkeypatch.setattr(toolbox.Toolbox, "compile", fail)
    with pytest.raises(paths.Problem, match="Its data is as it was"):
        cli.make_ready(paths.find(), installed.library, APP, boxed.for_a_container)
    assert installed.library.current(APP) == version


def test_a_second_click_while_preparing_starts_nothing(installed, monkeypatch):
    asked = []
    monkeypatch.setattr(cli.client, "ask", lambda *words, **_: asked.append(words))
    updated(monkeypatch)
    with open(installed.library.folder(APP) / "starting", "a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert cli.run_run(APP, False) == 0
    assert not asked and setup.ready(paths.find()) is None


# A job under the window, told apart by how long it takes.
JOB = """
import sys, time
sys.path[:0] = [{host!r}]
from kitedroid import progress, toolbox
window = progress._Window
def seen(*words):
    print("window shown", flush=True)
    return window(*words)
progress._Window = seen
def job(tell, cancel):
    tell(0, 2, "Working")
    end = time.monotonic() + {seconds}
    while time.monotonic() < end:
        cancel.wait(0.05)
    return "done"
try:
    print(progress.run(job, "Getting it ready", "kite-droid.test"), flush=True)
except toolbox.Cancelled:
    print("cancelled", flush=True)
"""


def job(desk, seconds: float) -> subprocess.Popen:  # noqa: F811
    words = JOB.format(host=str(ROOT / "host"), seconds=seconds)
    return desk.start([sys.executable, "-c", words], name="job")


def test_a_short_job_shows_no_window(desk):  # noqa: F811
    assert job(desk, 0.5).wait(timeout=30) == 0
    assert "done" in desk.log("job") and "window shown" not in desk.log("job")


def test_a_long_job_shows_a_window_and_goes_on_by_itself(desk):  # noqa: F811
    running = job(desk, 4)
    wait_for(lambda: "kite-droid.test" in app_ids(desk), "the window")
    assert running.wait(timeout=30) == 0
    assert "done" in desk.log("job")


def test_closing_the_window_cancels(desk):  # noqa: F811
    running = job(desk, 60)
    wait_for(lambda: "kite-droid.test" in app_ids(desk), "the window")
    with contextlib.suppress(subprocess.CalledProcessError):
        desk.run(["swaymsg", '[app_id="kite-droid.test"]', "kill"])
    assert running.wait(timeout=30) == 0
    assert "cancelled" in desk.log("job")


def test_on_the_package_alone_android_is_fetched_and_the_app_opens(tmp_path, desk, monkeypatch):  # noqa: F811
    """As after installing the package: our own parts and nothing of Android's. The images are the pinned
    ones, taken from a copy (tests/runtime/test_images.py has the fetching over a network)."""
    home = Home(tmp_path, desk)
    ours = home.data / "kite-droid/android"
    for name in ("system", "apex", "prepared"):
        (ours / name).unlink()
    for name, value in (("HOME", tmp_path), ("XDG_DATA_HOME", home.data)):
        monkeypatch.setenv(name, str(value))
    monkeypatch.setattr(progress, "_gtk", lambda: None)
    where = paths.find()
    assert not (where.android_files / "system").exists()
    assert images.install(ours, fetch.pins(), lambda _: None, given=ROOT / "cache/downloads")
    assert where.android_files == ours / "current"
    home.parts = setup.ensure(where, change=boxed.for_a_container)
    home.install(HELLO)
    home.start_helper()
    home.open_entry(APP)
    wait_for(lambda: icons.name_of(APP) in app_ids(desk), "the app's window")
    assert box_processes(desk, APP)


def test_hwui_s_functions_are_looked_up_here_and_a_wrong_place_is_refused(desk, installed):  # noqa: F811
    """Of the build that is here (platform/symbols.py). With a place outside its code, as of another build,
    the app says so in one line and nothing jumps (frames.c)."""
    environment = installed.parts.prepared / "environment"
    written = environment.read_text()
    looked_up = f"KD_HWUI={setup._platform('symbols').setting(Path('/'))}"
    assert looked_up in written.splitlines()
    # The same length: a made file of another size is made again.
    wrong = re.sub(r"0x[0-9a-f]+", lambda found: "0x" + "f" * (len(found[0]) - 2), looked_up)
    environment.chmod(0o600)
    environment.write_text(written.replace(looked_up, wrong))
    installed.start_helper()
    assert "did not start" in installed.open_entry(APP, fails=True)
    # The helper's logs: its environment has folders of its own.
    logged = Path(desk.programs.environment["XDG_STATE_HOME"])

    def said() -> str:
        return "".join(one.read_text(errors="replace") for one in logged.rglob("*") if one.is_file())

    wait_for(lambda: "KD_HWUI does not fit this Android's libhwui" in said(), "the refusal")
    assert "Fatal signal" not in said()
    assert not box_processes(desk, APP)
