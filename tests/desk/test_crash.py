"""What a person sees when an app stops, hangs or is closed, with the app of tests/apps/faults, and that
nothing of it is left behind."""

import subprocess
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import RENDER_NODE, Desk, in_container, wait_for
from person import Person
from test_launch import START, Home, app_ids, box_processes

ROOT = Path(__file__).resolve().parents[2]
FAULTS = ROOT / "build/tests/faults.apk"
APP = "org.kitedroid.faults"

pytestmark = pytest.mark.skipif(
    not (in_container() and Path("/system/bin/app_process64").exists() and FAULTS.exists()),
    reason="needs the desktop's container with Android in it, and tools/kd build: tools/kd test",
)


@pytest.fixture
def desk():
    with Desk(gpu=RENDER_NODE.exists()) as it:
        yield it


class Faults:
    def __init__(self, folder: Path, desk: Desk) -> None:
        self.desk = desk
        self.home = Home(folder, desk)
        assert self.home.install(FAULTS) == APP
        self.home.start_helper()
        self.you = Person(desk)
        self.home.open_entry(APP)

    def press(self, words: str) -> None:
        self.you.press(words)

    def kite(self, *words: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["kite-droid", *words],
            env=self.desk.programs.environment,
            capture_output=True,
            text=True,
            timeout=START,
            check=False,
        )

    def titles(self) -> list[str]:
        return self.desk.windows()

    def gone(self) -> None:
        wait_for(lambda: not box_processes(self.desk, APP), "every process of the app to go")

    def log(self) -> str:
        done = self.kite("logs", APP)
        assert done.returncode == 0 and "private" in done.stderr, done.stderr
        return done.stdout


@pytest.fixture
def faults(tmp_path, desk) -> Faults:
    return Faults(tmp_path, desk)


@pytest.mark.parametrize(
    "button, words",
    [("Java error", "IllegalStateException"), ("Native crash", "SIGSEGV")],
)
def test_a_crash_is_told_and_logged_and_only_a_click_starts_it_again(faults, button, words):
    faults.press(button)
    wait_for(lambda: faults.titles() == ["Faults stopped"], "the notice")
    faults.gone()
    assert app_ids(faults.desk) == [f"kite-droid-{APP}"]
    log = faults.log()
    assert words in log and "Faults 1.0: stopped" in log
    faults.press("Details")
    faults.you.find_text("Faults 1.0, ended with code")
    faults.press("Open again")
    faults.you.find_text("Endless loop")
    assert faults.titles() == ["Faults"]


def test_an_app_that_ends_itself_is_not_said_to_have_stopped(faults):
    faults.press("Leave")
    wait_for(lambda: not faults.titles(), "the window to go")
    faults.gone()
    assert ": stopped" not in faults.log()


def test_a_hanging_app_can_be_waited_for_or_closed(faults):
    faults.press("Endless loop")
    wait_for(lambda: "Faults isn't responding" in faults.titles(), "the question")
    faults.press("Wait")
    wait_for(lambda: faults.titles() == ["Faults"], "the question to go")
    # It asks again.
    wait_for(lambda: "Faults isn't responding" in faults.titles(), "the question anew")
    faults.press("Close")
    wait_for(lambda: not faults.titles(), "all windows to go")
    faults.gone()


def test_closing_the_window_pauses_and_stops_the_app_first(faults):
    faults.desk.run(["swaymsg", f'[app_id="kite-droid-{APP}"]', "kill"])
    wait_for(lambda: not faults.titles(), "the window to go")
    # Closed again while it saves: nothing more happens.
    assert faults.kite("stop", APP).returncode == 0
    faults.gone()
    log = faults.log()
    assert "faults: paused" in log and "faults: stopped" in log
    assert ": stopped with code" not in log


def test_stop_now_and_removal_leave_nothing(faults):
    assert faults.kite("stop", "--now", APP).returncode == 0
    assert not box_processes(faults.desk, APP) and not faults.titles()
    logs = Path(faults.desk.programs.environment["XDG_STATE_HOME"], "kite-droid/logs")
    assert (logs / f"{APP}.log").stat().st_mode & 0o777 == 0o600 and logs.stat().st_mode & 0o777 == 0o700
    faults.home.open_entry(APP)
    assert faults.kite("remove", APP).returncode == 0
    faults.gone()
    assert not list(logs.glob(f"{APP}.log*"))


def test_a_start_while_it_closes_waits_for_its_end(faults):
    old = set(box_processes(faults.desk, APP))
    # Closing the window only puts it to rest (test_life.py); a stop ends it.
    faults.desk.start(["kite-droid", "stop", APP], name="stop")
    wait_for(lambda: not faults.titles(), "the window to go")
    faults.home.open_entry(APP)
    assert faults.titles() == ["Faults"]
    now = set(box_processes(faults.desk, APP))
    assert now and not old & now


def test_a_helper_that_is_ended_while_an_app_closes_takes_it_along(faults):
    faults.desk.run(["swaymsg", f'[app_id="kite-droid-{APP}"]', "kill"])
    wait_for(lambda: not faults.titles(), "the window to go")
    helper = faults.desk.programs.started[faults.desk.pid_of("helper")]
    helper.terminate()
    assert helper.wait(10) == 0, faults.desk.log("helper")
    faults.gone()
