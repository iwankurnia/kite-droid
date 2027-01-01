"""The three numbers of freezing, with ten real apps in the helper: `tools/kd test life-numbers`. Not a test
of the run: it prints what it measured and fails only where it could not measure. The apps are the pinned
ones (tests/apps/fetch.py)."""

import os
import signal
import time
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import RENDER_NODE, Desk, wait_for
from person import Person
from test_launch import APP, CACHE, HELLO, START, Home, app_ids, box_processes, pytestmark  # noqa: F401
from test_life import TIMES, WORD, kite, saved, state, type_a_word

# The helper says when it thaws an app and when that app's next picture comes, and hides all windows but the
# last started when asked to (sway 1.10 tells no window that it is hidden).
CLOCK = """
import time
thaw, take = daemon.Installed.thaw, daemon.Installed._take
def timed_thaw(self):
    if self.frozen:
        self.begun = time.monotonic()
    thaw(self)
def timed_take(self, message):
    if getattr(self, "begun", 0) and type(message).__name__ in ("Present", "Buffer", "Shm", "Pong"):
        took = (time.monotonic() - self.begun) * 1000
        print(f"MEASURE {self.app} {type(message).__name__} {took:.1f}", file=sys.stderr, flush=True)
        if type(message).__name__ == "Present":
            self.begun = 0
    return take(self, message)
daemon.Installed.thaw, daemon.Installed._take = timed_thaw, timed_take
def hide(helper):
    for app in list(helper.apps.values())[:-1]:
        window = app.window
        if "_state" in vars(window):
            del window._state
        else:
            seen = window._state
            window._state = lambda seen=seen: {**seen(), "visible": False}
        window._changed()
made_again = daemon.Helper.__init__
def init_again(self, *words):
    made_again(self, *words)
    GLib.unix_signal_add(0, signal.SIGHUP, lambda: hide(self) or True)
daemon.Helper.__init__ = init_again
"""
TICK = os.sysconf("SC_CLK_TCK")


def family(root: int) -> list[int]:
    """The helper and all that it started: boxes, their processes and pasta."""
    parents = {}
    for name in os.listdir("/proc"):
        try:
            if name.isdigit():
                said = Path("/proc", name, "stat").read_text()
                parents[int(name)] = int(said.rsplit(")", 1)[1].split()[1])
        except OSError:
            pass
    found = [root]
    for pid in found:
        found += [child for child, parent in parents.items() if parent == pid]
    return found


def spent(pids: list[int]) -> float:
    """Seconds of processor time so far."""
    total = 0
    for pid in pids:
        try:
            words = Path("/proc", str(pid), "stat").read_text().rsplit(")", 1)[1].split()
        except OSError:
            continue
        total += int(words[11]) + int(words[12])
    return total / TICK


def own_memory(pids: list[int]) -> tuple[float, float]:
    """MB that only these processes hold, and their share of all they map."""
    own = pss = 0
    for pid in pids:
        try:
            said = Path("/proc", str(pid), "smaps_rollup").read_text()
        except OSError:
            continue
        for line in said.splitlines()[1:]:
            name, value = line.split()[0], int(line.split()[1])
            own += value if name.startswith("Private_") and "Huge" not in name else 0
            pss += value if name == "Pss:" else 0
    return own / 1024, pss / 1024


def measured(desk: Desk, what: str) -> list[float]:
    return [
        float(line.split()[3])
        for line in desk.log("helper").splitlines()
        if line.startswith("MEASURE ") and line.split()[2] == what
    ]


def test_numbers(tmp_path):
    with Desk(gpu=RENDER_NODE.exists()) as desk:
        home = Home(tmp_path, desk)
        ids = [home.install(HELLO)]
        for package in sorted(CACHE.glob("*.apk")):
            if len(ids) == 10:
                break
            try:
                ids.append(home.install(package))
            except Exception as problem:  # noqa: BLE001
                print(f"left out {package.name}: {problem}")
        assert len(ids) == 10, ids
        script = home.helper.read_text()
        end = "sys.exit(daemon.serve"
        times = TIMES.format(kept=900) + CLOCK
        home.helper.write_text(script.replace(end, times + end))
        home.start_helper()
        running = []
        # The hello app last, so that it is the one that stays in sight.
        for app in [*ids[1:], ids[0]]:
            try:
                kite(desk, "run", app)
                running.append(app)
            except AssertionError as problem:
                print(f"did not start: {app}: {str(problem)[:200]}")
        helper = desk.pid_of("helper")
        print(f"MEASURED apps open: {len(running)}")
        time.sleep(8)
        os.kill(helper, signal.SIGHUP)
        time.sleep(12)
        pids = family(helper)
        stopped = sum(Path(f"/proc/{p}/stat").read_text().rsplit(")", 1)[1].split()[0] == "T" for p in pids)
        before, begun = spent(pids), time.monotonic()
        time.sleep(15)
        share = (spent(pids) - before) / (time.monotonic() - begun) * 100
        hidden = f"one shown, {len(running) - 1} hidden"
        print(f"MEASURED {hidden}: {share:.3f} % of a core ({stopped} of {len(pids)} stopped)")
        frozen = [
            app
            for app in running
            if (found := box_processes(desk, app)) and all(state(p) == "T" for p in found)
        ]
        print(f"MEASURED apps frozen: {len(frozen)}")
        print("MEASURED not frozen:", [app for app in running[:-1] if app not in frozen])
        asleep = [p for app in frozen for p in box_processes(desk, app)]
        own, pss = own_memory(asleep)
        print(f"MEASURED memory of the frozen: {own:.0f} MB own, {pss:.0f} MB with its share")
        begun = time.monotonic()
        desk.run(["kite-droid", "--help"])
        print(f"MEASURED `kite-droid` alone takes {(time.monotonic() - begun) * 1000:.0f} ms to start")
        own, pss = own_memory(pids)
        print(f"MEASURED memory of all: {own:.0f} MB own, {pss:.0f} MB with its share of the shared")
        # Thawed by being seen again: when the app answers, and when its next picture is there.
        os.kill(helper, signal.SIGHUP)
        time.sleep(5)
        for what in ("Present", "Pong"):
            found = sorted(measured(desk, what))
            if found:
                middle = found[len(found) // 2]
                most = f"most {found[-1]:.0f} ms, of {len(found)}"
                print(f"MEASURED thaw to {what}: middle {middle:.0f} ms, {most}")
        # Closed, frozen, and opened again by the person.
        you = Person(desk)
        for app in running[:-1]:
            kite(desk, "stop", "--now", app)
        desk.run(["swaymsg", f'[app_id="kite-droid-{APP}"] focus'])
        type_a_word(desk, you)
        times_of = []
        for _ in range(5):
            desk.run(["swaymsg", f'[app_id="kite-droid-{APP}"] kill'])
            time.sleep(3)
            begun = time.monotonic()
            kite(desk, "run", APP)
            wait_for(lambda: app_ids(desk), "the window")
            times_of.append((time.monotonic() - begun) * 1000)
            time.sleep(2)
        times_of.sort()
        print(f"MEASURED `kite-droid run` of a frozen app to its window: {times_of[2]:.0f} ms", end="")
        print(f" (most {times_of[-1]:.0f})")
        found = measured(desk, "Present")[-5:]
        print("MEASURED thaw to new picture after reopening:", " ".join(f"{n:.0f}" for n in found), "ms")
        # Ended, and started again.
        kite(desk, "run", APP)
        desk.run(["swaymsg", f'[app_id="kite-droid-{APP}"] kill'])
        time.sleep(3)
        os.kill(helper, signal.SIGUSR1)
        wait_for(lambda: not box_processes(desk, APP), "the app to be ended")
        assert saved(home)
        begun = time.monotonic()
        kite(desk, "run", APP)
        took = time.monotonic() - begun
        you.find_text(WORD, START)
        print(f"MEASURED ended and started again: same screen and text, started in {took:.1f} s")
