"""Carries out the schedule (schedule.py): keeps each app's plan in its folder, holds the one timer for all
apps and hands what is due to the helper.

What an app asks for is gathered: the plan is looked at, and written, a few times a second at most."""

import json
import os
import sys
import threading
from typing import Protocol

from gi.repository import GLib

from . import schedule, timers
from .library import Library
from .messages import Alarm, Job, JobDone, Unschedule
from .paths import Problem
from .wakeup import Wakeup

FILE = "schedule.json"
FILE_AT_MOST = 1024 * 1024
# How long requests are gathered.
GATHER_MS = 250
# While the helper runs, systemd's timer is there only for the case that it is killed. So it is told at first
# and when nothing is left soon, else now and then, and of a time by which the helper has done it itself.
TELL_SOON_SECONDS = 5
TELL_SECONDS = 60
HELPER_KILLED_MS = 2 * schedule.MINUTE
# Something due this soon is not left to a timer that has to start a helper first.
SOON = 60 * schedule.SECOND


class Host(Protocol):
    def ending(self) -> bool: ...
    def world(self) -> schedule.World: ...
    def deliver(self, app: str, due: schedule.Due) -> None: ...
    def scheduled_changed(self) -> None: ...


class Scheduler:
    def __init__(self, library: Library, host: Host, wakeup: Wakeup) -> None:
        self.library, self.host, self.wakeup = library, host, wakeup
        self.plan = schedule.Schedule()
        self.boot_id = timers.boot_id()
        self.dirty: set[str] = set()
        self.gathering = 0
        self.telling = 0
        self.telling_soon = False
        self.told = False
        self.teller: threading.Thread | None = None
        self.timer = timers.Timer(timers.BOOTTIME, self.flush)
        self.clock = timers.Timer(timers.REALTIME, self._clock_set)
        for app in library.installed():
            self._read(app)
        self.clock.watch_the_clock()

    def _read(self, app: str) -> None:
        try:
            file = self.library.folder(app) / FILE
            with open(file, "rb") as held:
                said = json.loads(held.read(FILE_AT_MOST))
            self.plan.load(app, said, timers.now(), self.boot_id)
        except FileNotFoundError:
            return
        except (OSError, ValueError, RecursionError, Problem) as problem:
            # It costs this app its plan, which it makes again when it runs.
            print(f"kite-droidd: {app}: {problem}", file=sys.stderr)

    # --- what apps say ---

    def request(self, app: str, message: Alarm | Job | JobDone | Unschedule, exact: bool) -> None:
        """`exact`: the app may have alarms at their very time."""
        now = timers.now()
        if isinstance(message, Alarm):
            at = message.at if message.wall else now[1] + message.at
            self.plan.alarm(
                app,
                message.token,
                at=at,
                wall=message.wall,
                window=message.window,
                every=message.every,
                exact=exact or message.live,
                live=message.live,
                now=now,
            )
        elif isinstance(message, Job):
            self.plan.job(
                app,
                message.token,
                delay=message.delay,
                deadline=message.deadline,
                every=message.every,
                flex=message.flex,
                network=message.network,
                charging=message.charging,
                idle=message.idle,
                persisted=message.persisted,
                backoff=message.backoff,
                doubling=message.doubling,
                now=now,
            )
        elif isinstance(message, Unschedule):
            self.plan.unschedule(app, message.token, message.jobs)
        else:
            self.plan.done(app, message.token, message.again, now)
        self.changed(app)

    def running(self, app: str) -> list[str]:
        return self.plan.running(app)

    def ended(self, app: str) -> None:
        """Its process is gone: listeners with it, and a job that ran is tried again."""
        if app not in self.plan.apps():
            return
        self.plan.ended(app, timers.now())
        self.changed(app)

    def drop(self, app: str) -> None:
        """Stopped by the person, removed or its data cleared: nothing of its plan stays."""
        self.plan.drop(app)
        self.dirty.discard(app)
        forget(self.library, app)
        self.changed()

    def reload(self, app: str) -> None:
        """A command may have removed the app or its plan."""
        gone = app not in self.library.installed()
        if gone or (app not in self.dirty and not (self.library.folder(app) / FILE).exists()):
            self.plan.drop(app)
        self.changed()

    # --- time ---

    def changed(self, app: str = "") -> None:
        """Something is different: looked at, and written, shortly."""
        if app:
            self.dirty.add(app)
        if not self.gathering:
            self.gathering = GLib.timeout_add(GATHER_MS, self._gathered)

    def _gathered(self) -> bool:
        self.gathering = 0
        self.flush()
        return False

    def _clock_set(self) -> None:
        self.clock.watch_the_clock()
        self.flush()

    def flush(self) -> None:
        # Logging out: what is due waits for the next start.
        if self.host.ending():
            return
        now = timers.now()
        due = self.plan.due(now, self.host.world())
        self.timer.set(due.again)
        self.dirty.update(app for app, _ in (*due.ring, *due.start, *due.stop))
        self._write(now)
        self._tell_later()
        for app in dict.fromkeys([*due.warm, *(app for app, _ in (*due.ring, *due.start, *due.stop))]):
            try:
                self.host.deliver(app, due)
            except Exception as error:  # noqa: BLE001
                # One app's fault must not hold up the others.
                print(
                    f"kite-droidd: {app}: its alarm or job cannot be carried out: {error!r}", file=sys.stderr
                )
        self.host.scheduled_changed()

    def _write(self, now: tuple[int, int]) -> None:
        dirty, self.dirty = self.dirty, set()
        for app in dirty:
            try:
                folder = self.library.folder(app)
                said = self.plan.dump(app, now, self.boot_id)
                if said is None:
                    (folder / FILE).unlink(missing_ok=True)
                    continue
                new = folder / f"{FILE}.new"
                new.write_text(json.dumps(said), encoding="utf-8")
                os.replace(new, folder / FILE)
            except (OSError, Problem) as problem:
                # An app that has been removed meanwhile, or a full disk.
                print(f"kite-droidd: {app}: its plan cannot be written: {problem}", file=sys.stderr)

    def _tell_later(self) -> None:
        soon = not self.told or not self.plan.apps()
        if self.telling and (self.telling_soon or not soon):
            return
        if self.telling:
            GLib.source_remove(self.telling)
        self.telling_soon = soon
        seconds = TELL_SOON_SECONDS if soon else TELL_SECONDS
        self.telling = GLib.timeout_add_seconds(seconds, self._tell_systemd)

    def _tell_systemd(self) -> bool:
        if self.teller and self.teller.is_alive():
            return True
        self.telling, self.told = 0, True
        at = self.plan.wake_times(timers.now(), self.host.world())
        # systemd may take seconds, in which every app would stand still.
        later = None if at is None else at + HELPER_KILLED_MS
        self.teller = threading.Thread(target=self.wakeup.sync, args=(later,), daemon=True)
        self.teller.start()
        return False

    def needed(self) -> bool:
        """Whether the helper has to stay: nobody else would be there in time."""
        world, now = self.host.world(), timers.now()
        at = self.plan.wake_times(now, world)
        if self.dirty or self.gathering:
            return True
        if self.plan.waits_for_the_world(world, now):
            return True
        return bool(self.plan.apps()) and (not self.wakeup.works or (at is not None and at - now[0] < SOON))

    def close(self) -> None:
        for source in (self.gathering, self.telling):
            if source:
                GLib.source_remove(source)
        self.gathering = self.telling = 0
        if self.teller:
            self.teller.join()
        now = timers.now()
        self._write(now)
        self.wakeup.sync(self.plan.wake_times(now, self.host.world()))
        self.timer.close()
        self.clock.close()


def forget(library: Library, app: str) -> None:
    """Also for a command where no helper runs."""
    try:
        (library.folder(app) / FILE).unlink(missing_ok=True)
    except (OSError, Problem) as problem:
        print(f"kite-droid: {app}: its alarms cannot be forgotten: {problem}", file=sys.stderr)
