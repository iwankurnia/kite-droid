"""Alarms and jobs of our own app: they ring and run while it is open, and an exact alarm rings at its time
with the app ended and the helper stopped, started by what would be systemd's timer."""

import datetime
import json
import re
import signal
import time
import warnings
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import wait_for
from test_background import said
from test_launch import Home, app_ids, box_processes, home, pytestmark  # noqa: F401
from test_life import desk, install_with_times, kite, state  # noqa: F401

CLOCK = "org.kitedroid.clock"
TESTS = Path(__file__).resolve().parents[2] / "build/tests"
# In systemd's place: it writes down what it was asked to do.
SYSTEMCTL = """#!/bin/sh
echo "$*" >> "$HOME/systemctl"
"""


# The desktop's side with a quarter of an hour made a quarter of a minute, on a battery, and deaf to alarms:
# the apps ask for what Android lets them. It says which apps each wake-up started jobs of.
QUICK = """
import dataclasses, sys
from kitedroid import daemon, schedule
for name in ("APART", "JOBS_APART", "PERIOD_AT_LEAST", "FLEX_AT_LEAST"):
    setattr(schedule, name, 15_000)
asked, due, world = schedule.Schedule.job, schedule.Schedule.due, daemon.Helper.world
def job(self, app, token, **said):
    said["every"], said["flex"] = said["every"] // 60, said["flex"] // 60
    asked(self, app, token, **said)
def told(self, now, world):
    found = due(self, now, world)
    if found.start:
        print("WAKE", " ".join(sorted(app for app, _ in found.start)), file=sys.stderr, flush=True)
    return found
schedule.Schedule.job, schedule.Schedule.due = job, told
schedule.Schedule.alarm = lambda *_, **__: None
daemon.Helper.world = lambda self: dataclasses.replace(world(self), on_battery=True)
"""
FIVE = [f"org.kitedroid.cloc{number}" for number in range(1, 6)]


def within(seconds: float, condition, what: str) -> None:
    """As `wait_for`, for what takes as long as the apps' own times here."""
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, f"waited {seconds} s for {what}"
        time.sleep(0.05)


def logged(desk) -> str:  # noqa: F811
    logs = Path(desk.programs.environment["XDG_STATE_HOME"]).rglob("*")
    return "".join(file.read_text(errors="replace") for file in logs if file.is_file())


@pytest.mark.quiet
def test_an_alarm_rings_within_a_second_with_app_and_helper_ended(home, desk):  # noqa: F811
    own = Path(desk.programs.environment["HOME"])
    (own / "bin/systemctl").write_text(SYSTEMCTL)
    (own / "bin/systemctl").chmod(0o755)
    timer = Path(desk.programs.environment["XDG_CONFIG_HOME"]) / "systemd/user/kite-droid-wake.timer"
    install_with_times(home, TESTS / "clock.apk")
    plan = home.library.folder(CLOCK) / "schedule.json"

    home.open_entry(CLOCK)
    for words in ("clock set", "clock listener rang", "clock job 1 ran"):
        wait_for(lambda words=words: said(desk, words), words)
    assert said(desk, "clock exact may true") and said(desk, "clock pending true 2")
    wait_for(lambda: len(json.loads(plan.read_text())["alarms"]) == 1, "the exact alarm alone")
    held = json.loads(plan.read_text())
    assert [job["every"] for job in held["jobs"]] == [900_000]
    due = held["alarms"][0]["due"]

    # Logging out ends the app and the helper; what is left is the plan and the timer.
    helper = desk.programs.named["helper"]
    desk.programs.started[helper].send_signal(signal.SIGTERM)
    wait_for(lambda: not box_processes(desk, CLOCK), "the app to end")
    wait_for(lambda: desk.programs.started[helper].poll() is not None, "the helper to end")
    assert "enable kite-droid-wake.timer" in (own / "systemctl").read_text()
    when = re.search(r"OnCalendar=(.*) UTC", timer.read_text()).group(1)
    at = datetime.datetime.fromisoformat(when + "+00:00").timestamp()
    assert abs(at * 1000 - (due - 5000)) < 20, (at, due)
    assert not said(desk, "clock rang")

    time.sleep(max(0.0, at - time.time()))
    home.start_helper()  # systemd's socket does this when `wake` knocks
    kite(desk, "wake")
    wait_for(lambda: said(desk, "clock rang exact"), "the alarm")
    late = int(re.search(r"clock rang exact late (-?\d+)", logged(desk)).group(1))
    print("LATE", late)
    warnings.warn(f"LATE {late}", stacklevel=1)
    assert -50 <= late < 1000
    assert not app_ids(desk), "no window by itself"
    assert not said(desk, "clock rang cancelled")

    kite(desk, "stop", CLOCK)
    wait_for(lambda: not plan.exists(), "the plan to be forgotten")
    wait_for(lambda: not timer.exists(), "the timer to go")


def test_five_apps_with_jobs_every_quarter_of_an_hour_are_woken_together(home, desk):  # noqa: F811
    for number in range(1, 6):
        home.install(TESTS / f"clock{number}.apk")
    script = home.helper.read_text()
    end = "sys.exit(daemon.serve"
    home.helper.write_text(script.replace(end, QUICK + end))
    home.start_helper()
    for app in FIVE:
        home.open_entry(app)
    wait_for(lambda: logged(desk).count("clock set") == 5, "all five to have planned")
    for app in FIVE:
        desk.run(["swaymsg", f'[app_id="kite-droid-{app}"] kill'])

    def resting() -> bool:
        found = [pid for app in FIVE for pid in box_processes(desk, app)]
        return bool(found) and all(state(pid) == "T" for pid in found)

    within(60, resting, "all five to be frozen")
    before = desk.log("helper").count("WAKE ")

    def woken() -> list[list[str]]:
        lines = desk.log("helper").split("\n")
        return [line.split()[1:] for line in lines if line.startswith("WAKE ")][before:]

    within(60, lambda: len(woken()) >= 2, "two quarters of an hour")
    assert woken()[:2] == [FIVE, FIVE], woken()
    ran = logged(desk).count("clock job 2 ran")
    wait_for(lambda: logged(desk).count("clock job 2 ran") >= ran, "their jobs to run")
    within(60, resting, "them to rest again")
    assert not app_ids(desk)
