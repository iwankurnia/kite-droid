"""A whole day in an hour (M7.6): six real apps, one of them taken up each minute, and what they cost measured
at the end of every minute. `tools/kd test day` (an hour) or `day-short` (four minutes, to see that it works).
Not a test of the run: it prints what it measured, and fails only where an app or the helper failed.

The desktop here is sway 1.10, which tells no window that it is hidden: the helper is told to say so for the
apps the made-up person has left, as a desktop that reports it would."""

import os
import signal
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/desk"))

from desk import RENDER_NODE, Desk
from measure_life import family, own_memory
from person import Person
from test_launch import CACHE, Home, box_processes, pytestmark  # noqa: F401
from test_life import kite, state

APPS = (
    "org.fossify.notes",
    "net.gsantner.markor",
    "com.kunzisoft.keepass.libre",
    "de.danoeh.antennapod",
    "org.fossify.gallery",
    "org.breezyweather",
)
SLOTS, SECONDS = map(int, os.environ.get("KD_DAY", "60,60").split(","))
TICK = os.sysconf("SC_CLK_TCK")

# Added to the helper: on SIGHUP, the apps named in the file are told that they are hidden, the others that
# they are seen.
HIDE = """
import signal
from pathlib import Path
from gi.repository import GLib
def hide(helper):
    unseen = Path({named!r}).read_text().split()
    for installed in list(helper.apps.values()):
        window = installed.window
        if window is None:
            continue
        if installed.app in unseen and "_state" not in vars(window):
            seen = window._state
            window._state = lambda seen=seen: {{**seen(), "visible": False}}
            window._changed()
        elif installed.app not in unseen and "_state" in vars(window):
            del window._state
            window._changed()
made_again = daemon.Helper.__init__
def init_again(self, *words):
    made_again(self, *words)
    GLib.unix_signal_add(0, signal.SIGHUP, lambda: hide(self) or True)
daemon.Helper.__init__ = init_again
"""

# What is measured: name, and whether it is counted anew each minute (a rate) or is how much there is.
MEASURES = {
    "processes": False,
    "private MB": False,
    "PSS MB": False,
    # What the system has put aside: without it, memory that grows and is swapped out looks like none.
    "swapped MB": False,
    "threads": False,
    "open files": False,
    "sockets": False,
    "disk MB": False,
    "helper private MB": False,
    "helper open files": False,
    "helper threads": False,
    "processor s": True,
    "wake-ups": True,
}


def read(path: str) -> str:
    try:
        return Path(path).read_text()
    except OSError:
        return ""


def open_files(pid: int) -> tuple[int, int]:
    """Open files, and how many of them are sockets."""
    found = []
    try:
        for name in os.listdir(f"/proc/{pid}/fd"):
            try:
                found.append(os.readlink(f"/proc/{pid}/fd/{name}"))
            except OSError:
                pass
    except OSError:
        pass
    return len(found), sum(one.startswith("socket:") for one in found)


def swapped(pid: int) -> float:
    for line in read(f"/proc/{pid}/smaps_rollup").splitlines():
        if line.startswith("Swap:"):
            return int(line.split()[1]) / 1024
    return 0.0


def threads(pid: int) -> list[str]:
    try:
        return os.listdir(f"/proc/{pid}/task")
    except OSError:
        return []


def counted(pids: list[int]) -> dict[tuple[str, int], float]:
    """Processor seconds and wake-ups of each thread so far. Kept by thread, so that one that ends takes
    nothing off the others' sum."""
    found = {}
    for pid in pids:
        for task in threads(pid):
            words = read(f"/proc/{pid}/task/{task}/stat").rsplit(")", 1)[-1].split()
            if words:
                found["processor s", int(task)] = (int(words[11]) + int(words[12])) / TICK
            for line in read(f"/proc/{pid}/task/{task}/status").splitlines():
                if line.startswith("voluntary_ctxt_switches:"):
                    found["wake-ups", int(task)] = int(line.split()[1])
    return found


def on_disk(folder: Path) -> float:
    total = 0
    for place, _, files in os.walk(folder):
        for name in files:
            try:
                total += os.lstat(os.path.join(place, name)).st_blocks * 512
            except OSError:
                pass
    return total / 1e6


def sample(helper: int, folder: Path, before: dict) -> tuple[dict[str, float], dict]:
    pids = family(helper)
    files = [open_files(pid) for pid in pids]
    private, pss = own_memory(pids)
    now = counted(pids)
    spent = {"processor s": 0.0, "wake-ups": 0.0}
    for (what, task), value in now.items():
        spent[what] += value - before.get((what, task), 0)
    found = {
        "processes": len(pids),
        "private MB": private,
        "PSS MB": pss,
        "swapped MB": sum(swapped(pid) for pid in pids),
        "threads": sum(len(threads(pid)) for pid in pids),
        "open files": sum(count for count, _ in files),
        "sockets": sum(count for _, count in files),
        "disk MB": on_disk(folder),
        "helper private MB": own_memory([helper])[0],
        "helper open files": open_files(helper)[0],
        "helper threads": len(threads(helper)),
        **spent,
    }
    return found, now


def slope(values: list[float]) -> float:
    """Per hour, by least squares, of values one slot apart."""
    middle, mean = (len(values) - 1) / 2, sum(values) / len(values)
    spread = sum((i - middle) ** 2 for i in range(len(values)))
    return sum((i - middle) * (v - mean) for i, v in enumerate(values)) / spread * 3600 / SECONDS


def table(samples: list[dict[str, float]]) -> None:
    half = samples[len(samples) // 2 :]
    # Twelve slots: each app once left hidden and once closed, so that the two ends are in the same state.
    around = min(2 * len(APPS), max(1, len(half) // 2))
    print(f"MEASURED {len(samples)} samples, one each {SECONDS} s; the ends are means of {around}")
    print("| what | start of the last half | its end | change | per hour, last half |")
    print("|---|---|---|---|---|")
    for name in MEASURES:
        values = [one[name] for one in half]
        first, last = sum(values[:around]) / around, sum(values[-around:]) / around
        change = f"{(last - first) / first * 100:+.1f} %" if first else "-"
        print(f"| {name} | {first:.2f} | {last:.2f} | {change} | {slope(values):+.2f} |")


def test_a_day(tmp_path):
    with Desk(gpu=RENDER_NODE.exists()) as desk:
        home = Home(tmp_path, desk)
        ids = [home.install(max(CACHE.glob(f"{app}_*.apk"))) for app in APPS]
        named = tmp_path / "hidden"
        named.write_text("")
        script = home.helper.read_text()
        end = "sys.exit(daemon.serve"
        assert end in script
        home.helper.write_text(script.replace(end, HIDE.format(named=str(named)) + end))
        home.start_helper()
        helper = desk.pid_of("helper")
        you = Person(desk)
        hidden: set[str] = set()
        samples, before = [], {}
        print("SAMPLE slot,app,then,running,frozen," + ",".join(MEASURES), flush=True)

        def tell() -> None:
            named.write_text(" ".join(hidden))
            os.kill(helper, signal.SIGHUP)

        start = time.monotonic()
        for slot in range(SLOTS):
            app = ids[slot % len(ids)]
            # In turn, and differently each round: left hidden, or its window closed.
            then = "closed" if (slot + slot // len(ids)) % 2 else "hidden"
            kite(desk, "run", app)
            # Only now is the helper sure to listen for the signal: before that it would end it.
            hidden.update(ids[: slot + 1])
            hidden.discard(app)
            tell()
            desk.run(["swaymsg", "layout", "tabbed"])
            time.sleep(min(6, SECONDS / 4))
            # Scrolled up and down, which every one of them bears and which changes nothing of the person's.
            for ends in ((640, 500, 640, 250), (640, 250, 640, 500)):
                you.drag(*ends, still=False)
                time.sleep(1)
            if then == "closed":
                desk.run(["swaymsg", f'[app_id="kite-droid-{app}"] kill'])
            else:
                hidden.add(app)
                tell()
            time.sleep(max(0, start + (slot + 1) * SECONDS - time.monotonic()))
            boxes = [found for one in ids if (found := box_processes(desk, one))]
            frozen = sum(all(state(pid) == "T" for pid in found) for found in boxes)
            found, before = sample(helper, tmp_path, before)
            samples.append(found)
            row = [slot, app, then, len(boxes), frozen, *(f"{found[name]:.2f}" for name in MEASURES)]
            line = ",".join(map(str, row))
            print("SAMPLE", line, flush=True)
        table(samples)
        print("HELPER", desk.log("helper")[-4000:])
        assert Path(f"/proc/{helper}").exists(), "the helper ended"
