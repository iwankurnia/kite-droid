"""When each app is due for an alarm or a job. Plain logic without clock, timer or file: times go in, the
apps to wake and the next moment come out (docs/life.md, "Alarms and jobs").

Every time is in milliseconds. Two clocks are given: `wall`, which follows the person's clock, and `boot`,
which goes on through sleep and never jumps. What the app asks for is not trusted: it is bounded here.
"""

from collections.abc import Callable
from dataclasses import asdict, dataclass, field, fields

SECOND = 1000
MINUTE = 60 * SECOND
DAY = 24 * 60 * MINUTE

ALARMS_AT_MOST = 100
JOBS_AT_MOST = 100
TOKEN_AT_MOST = 64
# No further ahead than this; anything later is this.
AHEAD_AT_MOST = 3650 * DAY
# Between two wakes of an app with nothing on the screen, as Android spaces them while it rests: exact alarms,
# which need a permission, and all the rest (idle, repeating and inexact alarms, and jobs).
EXACT_APART = MINUTE
APART = 15 * MINUTE
# Android's shortest repeat of an alarm and of a job, and the least share of a job's period left open.
REPEAT_AT_LEAST = MINUTE
PERIOD_AT_LEAST = 15 * MINUTE
FLEX_AT_LEAST = 5 * MINUTE
# An inexact alarm may wait for others by this part of its delay, and this long at most.
SLACK_PART = 0.75
SLACK_AT_MOST = 15 * MINUTE
# On battery, jobs wait for each other for at most this long and this often.
JOBS_APART = 15 * MINUTE
# An ended app takes a while to start: an exact alarm has it started this long before.
LEAD = 5 * SECOND
# One run of a job, at most.
RUN_AT_MOST = 10 * MINUTE
# A job that failed is tried again after this, doubled or added to each time, and never later than this.
BACKOFF_AT_LEAST = 10 * SECOND
BACKOFF_AT_MOST = 5 * 60 * MINUTE


@dataclass
class Alarm:
    token: str
    # When it is due, on the clock named by `wall`.
    due: int
    # By the person's clock (`RTC`), or by time gone by (`ELAPSED_REALTIME`).
    wall: bool
    # How much later than `due` it may ring; 0 for an exact one.
    window: int = 0
    every: int = 0
    exact: bool = False
    # Rung on a listener in the app's process, so it goes with the process and is not written down.
    live: bool = False


@dataclass
class Job:
    token: str
    # Not before, and (0: no such time) not after, on the boot clock.
    earliest: int
    latest: int = 0
    # The period, how long before its end the job may run, and when the present one ends.
    every: int = 0
    flex: int = 0
    ends: int = 0
    network: str = ""  # "", "any" or "unmetered"
    charging: bool = False
    idle: bool = False
    persisted: bool = False
    backoff: int = 30 * SECOND
    doubling: bool = True
    failures: int = 0
    running: bool = False
    # When it last started, and whether it was stopped before it said that it had finished.
    began: int = 0
    stopped: bool = False


@dataclass
class World:
    """What of the computer a job may ask for."""

    connected: bool = True
    metered: bool = False
    on_battery: bool = False
    saving: bool = False
    idle: bool = False
    # Apps of which something is on the screen: they are not held to the times between wakes.
    shown: frozenset[str] = frozenset()


@dataclass
class Due:
    """What is to be done now, and when to look again."""

    # Apps to have started for an exact alarm that is near, without ringing it yet.
    warm: list[str] = field(default_factory=list)
    # (app, token) of alarms to ring and of jobs to start or to stop.
    ring: list[tuple[str, str]] = field(default_factory=list)
    start: list[tuple[str, str]] = field(default_factory=list)
    stop: list[tuple[str, str]] = field(default_factory=list)
    # The next moment by itself, on the boot clock; None where only an event can bring one.
    again: int | None = None


@dataclass
class _App:
    alarms: dict[str, Alarm] = field(default_factory=dict)
    jobs: dict[str, Job] = field(default_factory=dict)
    # When it was last woken without anything of it on the screen, on the boot clock.
    woken: int | None = None
    warmed: str = ""


def _bounded(value: int, least: int, most: int) -> int:
    return max(least, min(most, value))


class Schedule:
    def __init__(self) -> None:
        self._apps: dict[str, _App] = {}
        self._jobs_ran: int | None = None

    # --- what apps ask ---

    def alarm(
        self,
        app: str,
        token: str,
        *,
        at: int,
        wall: bool,
        now: tuple[int, int],
        window: int = -1,
        every: int = 0,
        exact: bool = False,
        live: bool = False,
    ) -> None:
        """`at` on the named clock; `window` below 0 for one that the app leaves to us. The same token
        takes the place of the one before. `exact` is whether the app may ask for that."""
        held = self._app(app)
        if token not in held.alarms and len(held.alarms) >= ALARMS_AT_MOST:
            return
        clock = now[0] if wall else now[1]
        at = _bounded(at, clock, clock + AHEAD_AT_MOST)
        every = _bounded(every, REPEAT_AT_LEAST, AHEAD_AT_MOST) if every > 0 else 0
        exact = exact and window == 0 and not every
        if not exact:
            # Also where an exact one was asked for without the permission.
            share = int((at - clock) * SLACK_PART)
            window = window if window > 0 else min(share, SLACK_AT_MOST)
            window = min(window, AHEAD_AT_MOST)
        held.alarms[token] = Alarm(token, at, wall, 0 if exact else window, every, exact, live)

    def job(
        self,
        app: str,
        token: str,
        *,
        now: tuple[int, int],
        delay: int = 0,
        deadline: int = 0,
        every: int = 0,
        flex: int = 0,
        **wants: object,
    ) -> None:
        """`wants` are the fields of `Job` that an app may say: network, charging, idle, persisted,
        backoff, doubling."""
        held = self._app(app)
        if token not in held.jobs and len(held.jobs) >= JOBS_AT_MOST:
            return
        boot = now[1]
        job = Job(token, boot + _bounded(delay, 0, AHEAD_AT_MOST), **wants)
        job.backoff = _bounded(job.backoff, BACKOFF_AT_LEAST, BACKOFF_AT_MOST)
        if every > 0:
            job.every = _bounded(every, PERIOD_AT_LEAST, AHEAD_AT_MOST)
            job.flex = _bounded(flex or job.every, FLEX_AT_LEAST, job.every)
            job.ends = boot + job.every
            job.earliest = job.ends - job.flex
        elif deadline > 0:
            job.latest = boot + _bounded(deadline, delay, AHEAD_AT_MOST)
        before = held.jobs.get(token)
        if before and before.running:
            # Scheduled again from inside itself: the new one waits for its own time.
            job.running = False
        held.jobs[token] = job

    def unschedule(self, app: str, token: str, jobs: bool) -> None:
        """One alarm or job, or with an empty token all of that kind."""
        if held := self._apps.get(app):
            kind = held.jobs if jobs else held.alarms
            if token:
                kind.pop(token, None)
            else:
                kind.clear()

    def done(self, app: str, token: str, again: bool, now: tuple[int, int]) -> None:
        """A job has finished; `again` where it wants to be tried once more."""
        held = self._apps.get(app)
        job = held.jobs.get(token) if held else None
        if job and job.stopped and not job.running and not again and not job.every:
            # It says, having been stopped, that it does not want to be tried again.
            del held.jobs[token]
        if not job or not job.running:
            return
        job.running = False
        boot = now[1]
        if again:
            # A deadline forces one run; tries after that wait for their conditions.
            job.latest = 0
            job.failures = min(job.failures + 1, 30)
            wait = job.backoff * (2 ** (job.failures - 1) if job.doubling else job.failures)
            job.earliest = boot + min(wait, BACKOFF_AT_MOST)
        elif job.every:
            job.failures = 0
            # One run in each period: the next may start when the next period's flex does.
            job.ends += job.every
            if job.ends - job.flex < boot:
                job.ends = boot + job.every
            job.earliest = job.ends - job.flex
        else:
            del held.jobs[token]

    def running(self, app: str) -> list[str]:
        held = self._apps.get(app)
        return [job.token for job in held.jobs.values() if job.running] if held else []

    def drop(self, app: str) -> None:
        self._apps.pop(app, None)

    def ended(self, app: str, now: tuple[int, int]) -> None:
        """The app's process has ended: its listeners with it, and a job that ran is tried again."""
        for token in self.running(app):
            self.done(app, token, True, now)
        if held := self._apps.get(app):
            held.alarms = {token: alarm for token, alarm in held.alarms.items() if not alarm.live}

    # --- what is due ---

    def due(self, now: tuple[int, int], world: World) -> Due:
        """Takes what has come due. Alarms that were missed ring once."""
        wall, boot = now
        found = Due()
        ringing = {
            (name, token)
            for name, app in self._apps.items()
            for token, alarm in app.alarms.items()
            if self._alarm_at(name, app, alarm, now, world) <= boot
        }
        jobs = self._jobs_now(now, world, found, bool(ringing))
        for name, app in self._apps.items():
            rang = False
            for alarm in list(app.alarms.values()):
                if (name, alarm.token) not in ringing:
                    continue
                found.ring.append((name, alarm.token))
                rang = True
                clock = wall if alarm.wall else boot
                if alarm.every:
                    # The next one that is still to come, however many were missed.
                    alarm.due += ((clock - alarm.due) // alarm.every + 1) * alarm.every
                else:
                    del app.alarms[alarm.token]
            starting = jobs.get(name, [])
            found.start += [(name, token) for token in starting]
            if (rang or starting) and name not in world.shown:
                app.woken = boot
            if rang:
                app.warmed = ""
        self._warm(now, world, found)
        found.again = self._next(now, world)
        return found

    def _alarm_at(self, name: str, app: _App, alarm: Alarm, now: tuple[int, int], world: World) -> int:
        """When it rings at the latest, on the boot clock."""
        wall, boot = now
        due = alarm.due - wall + boot if alarm.wall else alarm.due
        # One that may wait rings with whatever wakes us first once `due` has passed.
        at = due + alarm.window if due > boot else due
        if name not in world.shown and app.woken is not None:
            at = max(at, app.woken + (EXACT_APART if alarm.exact else APART))
        return at

    @staticmethod
    def _held_back(name: str, world: World) -> bool:
        return world.saving and name not in world.shown

    def _forced(self, name: str, job: Job, boot: int, world: World) -> bool:
        """Its deadline has passed, so it runs whatever it still waits for."""
        return bool(job.latest) and boot >= job.latest and not self._held_back(name, world)

    @staticmethod
    def _spaced(name: str, app: _App, at: int, world: World) -> int:
        """Not too soon after the last wake. No deadline goes before this, or an app that plans a job for
        "now at the latest" again and again would never rest."""
        return at if name in world.shown or app.woken is None else max(at, app.woken + APART)

    def _allows(self, name: str, job: Job, world: World) -> bool:
        if self._held_back(name, world):
            return False
        if job.network and not world.connected:
            return False
        if job.network == "unmetered" and world.metered:
            return False
        return (not job.charging or not world.on_battery) and (not job.idle or world.idle)

    def _job_at(self, name: str, app: _App, job: Job, boot: int, world: World) -> int:
        """When it may start, on the boot clock, its conditions being met."""
        at = job.earliest
        if name not in world.shown and world.on_battery and self._jobs_ran is not None:
            at = max(at, self._jobs_ran + JOBS_APART)
        return self._spaced(name, app, min(at, job.latest) if job.latest else at, world)

    def _job_wakes(self, name: str, app: _App, job: Job, boot: int, world: World) -> int:
        """When we wake for it. On battery a periodic one waits for the end of its period, so that those
        of several apps meet; it runs sooner only where something else has woken us."""
        at = self._job_at(name, app, job, boot, world)
        if job.every and world.on_battery and name not in world.shown:
            return max(at, job.ends)
        return at

    def _jobs_now(self, now: tuple[int, int], world: World, found: Due, awake: bool) -> dict[str, list[str]]:
        boot = now[1]
        starting: dict[str, list[str]] = {}
        ready: list[tuple[str, Job]] = []
        for name, app in self._apps.items():
            for job in app.jobs.values():
                forced = self._forced(name, job, boot, world)
                if job.running:
                    if boot - job.began >= RUN_AT_MOST or not (self._allows(name, job, world) or forced):
                        found.stop.append((name, job.token))
                elif (forced or self._allows(name, job, world)) and self._job_at(
                    name, app, job, boot, world
                ) <= boot:
                    ready.append((name, job))
        # One wake-up for all that are due, and with them those that may as well come now.
        if awake or any(self._job_wakes(n, self._apps[n], job, boot, world) <= boot for n, job in ready):
            awake = True
        if ready and awake:
            self._jobs_ran = boot
            for name, job in ready:
                job.running, job.stopped, job.began = True, False, boot
                starting.setdefault(name, []).append(job.token)
        # Nothing is waited for from an app that is told to stop.
        for name, token in found.stop:
            self._apps[name].jobs[token].stopped = True
            self.done(name, token, True, now)
        return starting

    def _warm(self, now: tuple[int, int], world: World, found: Due) -> None:
        boot = now[1]
        for name, app in self._apps.items():
            for alarm in app.alarms.values():
                at = self._alarm_at(name, app, alarm, now, world)
                if alarm.exact and boot < at <= boot + LEAD and app.warmed != alarm.token:
                    app.warmed = alarm.token
                    found.warm.append(name)

    def _next(self, now: tuple[int, int], world: World) -> int | None:
        boot = now[1]
        times = []
        for name, app in self._apps.items():
            for alarm in app.alarms.values():
                at = self._alarm_at(name, app, alarm, now, world)
                if alarm.exact and app.warmed != alarm.token and at - LEAD > boot:
                    at -= LEAD
                times.append(at)
            for job in app.jobs.values():
                if job.running:
                    times.append(job.began + RUN_AT_MOST)
                    continue
                if self._allows(name, job, world):
                    times.append(self._job_wakes(name, app, job, boot, world))
                elif job.latest and not self._held_back(name, world):
                    times.append(self._spaced(name, app, job.latest, world))
        return max(boot, min(times)) if times else None

    def wants(self, what: str) -> bool:
        """Whether any job asks for the network or for the person to be away."""
        return any(getattr(job, what) for app in self._apps.values() for job in app.jobs.values())

    def waits_for_the_world(self, world: World, now: tuple[int, int]) -> bool:
        """Whether a job is due and only something of the computer is missing: then only an event helps,
        and somebody must be there to hear it."""
        return any(
            not job.running and job.earliest <= now[1] and not self._allows(name, job, world)
            for name, app in self._apps.items()
            for job in app.jobs.values()
        )

    def wake_times(self, now: tuple[int, int], world: World) -> int | None:
        """The next moment on the wall clock at which a helper that is not running must be there."""
        wall, boot = now
        at = self._next(now, world)
        return None if at is None else wall + at - boot

    # --- what is kept on disk ---

    def _app(self, app: str) -> _App:
        return self._apps.setdefault(app, _App())

    def apps(self) -> list[str]:
        return [name for name, app in self._apps.items() if app.alarms or app.jobs]

    def dump(self, app: str, now: tuple[int, int], boot_id: str) -> dict | None:
        """What to write for the app; None where there is nothing."""
        held = self._apps.get(app)
        if not held or not (held.alarms or held.jobs):
            return None
        # Times on the boot clock mean nothing after a restart, so each carries the clocks it was read by.
        return {
            "boot": boot_id,
            "wall": now[0] - now[1],
            "woken": held.woken,
            "alarms": [asdict(alarm) for alarm in held.alarms.values() if not alarm.live],
            "jobs": [asdict(job) for job in held.jobs.values()],
        }

    def load(self, app: str, said: object, now: tuple[int, int], boot_id: str) -> None:
        """What `dump` gave. Anything wrong in it costs this app its plan, and no other."""
        try:
            same = said["boot"] == boot_id
            # How far the boot clock of then is from that of now.
            shift = 0 if same else said["wall"] - (now[0] - now[1])
            if not isinstance(shift, int):
                raise TypeError("no time")
            held = _App()
            for one in said["alarms"][:ALARMS_AT_MOST]:
                alarm = _read(Alarm, one)
                if not alarm.wall:
                    alarm.due += shift
                held.alarms[alarm.token] = alarm
            for one in said["jobs"][:JOBS_AT_MOST]:
                job = _read(Job, one)
                job.running = False
                job.earliest += shift
                job.latest += shift if job.latest else 0
                job.ends += shift if job.ends else 0
                if same or job.persisted:
                    held.jobs[job.token] = job
            if same and isinstance(said["woken"], int):
                held.woken = said["woken"]
        except (KeyError, TypeError, ValueError) as problem:
            raise ValueError(f"the plan of {app} cannot be read: {problem}") from problem
        self._apps[app] = held


def _read(kind: Callable, said: dict) -> object:
    for one in fields(kind):
        if one.name in said and type(said[one.name]) is not one.type:
            raise ValueError(f"{one.name} is not {one.type.__name__}")
    return kind(**said)
