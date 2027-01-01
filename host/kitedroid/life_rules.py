"""When an app is shown, hidden, in the background, frozen or ended: the rules of docs/life.md, and nothing
that carries them out. What has happened and the time go in, changes come out, with the next moment to ask
again. No timer, no clock, no file: the helper needs one timer for all apps, and none while nothing is due.

Times are whole milliseconds of a clock that stands still while the computer sleeps
(`GLib.get_monotonic_time() // 1000`)."""

import math
from collections.abc import Callable
from dataclasses import dataclass, field, fields
from enum import Enum


class State(Enum):
    SHOWN = "shown"  # its window can be seen
    HIDDEN = "hidden"  # it has a window nobody can see, and runs
    BACKGROUND = "background"  # it has no window, and runs
    SAVING = "saving"  # asked to put its things away; it still runs
    FROZEN = "frozen"  # it keeps its memory and does nothing
    ENDED = "ended"  # no process; these rules have forgotten it


class Reason(Enum):
    """Why an app that nobody sees still runs."""

    RECORDING = "recording"  # camera, microphone or screen, as the desktop's side sees it
    SOUND = "sound"  # it plays, as the desktop's side sees it
    ALLOWED = "allowed"  # it has a foreground service, and the person lets this app run in the background
    WORK = "work"  # it was woken for something
    BUSY = "busy"  # the desktop's side is in the middle of something for it
    CLAIM = "claim"  # it has a foreground service: its own word, so only for a time
    GRACE = "grace"  # nothing; it may finish what it was at


class Why(Enum):
    """What led to a change, for the log and for what the person is told."""

    SEEN = "the window can be seen"
    UNSEEN = "the window cannot be seen"
    CLOSED = "the window was closed"
    WOKEN = "it was woken"
    ACTIVE = "it has something to do"
    IDLE = "it has nothing to do"
    CLAIM_SPENT = "its time in the background is used up"
    SAVED = "it has saved"
    NO_ANSWER = "it did not say in time that it has saved"
    WORK_DONE = "it was started for work that is over"
    UNUSED = "it was not used for long"
    MEMORY = "memory is short"
    STOPPED = "it was stopped"


class Wake(Enum):
    PRESSED = "pressed"  # the person pressed its notification, a media key, or answered its question
    EVENT = "event"  # an alarm or a message for it
    JOB = "job"  # planned work


class Power(Enum):
    MAINS = "mains"
    BATTERY = "battery"
    SAVING = "saving"


@dataclass(frozen=True)
class Times:
    """In seconds. The reasons are in docs/life.md."""

    hidden: float = 60
    closed: float = 10
    claim: float = 30 * 60
    busy: float = 10 * 60
    woken: float = 30
    job: float = 10 * 60
    save: float = 5
    kept: float = 30 * 60

    def __post_init__(self) -> None:
        for each in fields(self):
            value = getattr(self, each.name)
            number = isinstance(value, (int, float)) and not isinstance(value, bool)
            if not number or not math.isfinite(value) or value < 0:
                raise ValueError(f"The time {each.name!r} is a number of seconds, 0 or more, not {value!r}.")
        if min(self.save, self.woken, self.job) < 1:
            raise ValueError("An app gets a second at least to save, and for what it is woken for.")

    def ms(self, name: str) -> int:
        return round(getattr(self, name) * 1000)


DEFAULTS = {
    Power.MAINS: Times(),
    Power.BATTERY: Times(hidden=30, claim=10 * 60),
    Power.SAVING: Times(hidden=10, claim=5 * 60),
}


@dataclass(frozen=True)
class Change:
    """To be carried out in the order given. From `FROZEN` to anything but `ENDED` is a thaw, from `ENDED` to
    anything a start. `ask` numbers the request to save, and the app's answer carries it."""

    app: str
    was: State
    now: State
    why: Why
    ask: int = 0


@dataclass(frozen=True)
class Outcome:
    changes: list[Change]
    # When to call `tick`, on the caller's clock; None where only an event can change anything.
    again: int | None


class _Ending(Enum):
    """What a request to save leads to, by how much can still prevent it."""

    FREEZE = 0
    END = 1
    STOP = 2


# So many milliseconds later than asked, and the clock has jumped.
JUMP = 2000

RUNNING = (State.HIDDEN, State.BACKGROUND)
# Reasons that last only so long, until the person uses the app again.
LIMITED = (Reason.BUSY, Reason.CLAIM, Reason.GRACE)
# What an app may do for long before its time frozen begins to count.
COUNTS_AS_USE = (Reason.RECORDING, Reason.SOUND, Reason.ALLOWED, Reason.CLAIM)
# What brings a frozen app back. Its own claims are not among them.
THAWS = (Reason.ALLOWED, Reason.WORK)
# What keeps an app that is being ended for its memory.
SPARES = (Reason.RECORDING, Reason.SOUND, Reason.ALLOWED, Reason.WORK)


def _nothing_spent() -> dict[Reason, int]:
    return dict.fromkeys(LIMITED, 0)


@dataclass
class _App:
    name: str
    state: State
    window: bool
    visible: bool
    # When the person last used it, or it last went on for a reason of COUNTS_AS_USE.
    used: int
    # Started for work, and never seen since.
    for_work: bool = False
    claims: bool = False
    sound: bool = False
    recording: bool = False
    busy: bool = False
    # How long it has lived on each limited reason since the person last used it.
    spent: dict[Reason, int] = field(default_factory=_nothing_spent)
    work_began: int = 0
    work_until: int = 0
    ending: _Ending = _Ending.FREEZE
    ending_why: Why = Why.IDLE
    save_until: int = 0
    ask: int = 0
    saved: bool = False


class Rules:
    """Every event gives an `Outcome`. An event about an app that does not run is passed over, unless it
    starts it (`shown`, `woken`)."""

    def __init__(self, now: int, times: dict[Power, Times] | None = None, power: Power = Power.MAINS) -> None:
        self._times = {**DEFAULTS, **(times or {})}
        self._power = power
        self._apps: dict[str, _App] = {}
        self._allowed: set[str] = set()
        self._asks = 0
        # The caller's clock when last seen, and our own, which never jumps.
        self._caller = now
        self._now = 0
        self._changes: list[Change] = []

    # --- what can be asked ---

    def state(self, app: str) -> State:
        found = self._apps.get(app)
        return found.state if found else State.ENDED

    def reason(self, app: str) -> Reason | None:
        """Why it runs though nobody sees it; None where it is seen, saving, frozen or ended."""
        found = self._apps.get(app)
        return self._reason(found) if found and found.state in RUNNING else None

    # --- what happens ---

    def tick(self, now: int) -> Outcome:
        """The moment that the last outcome named has come. Too early or too late does no harm."""
        return self._after(now, lambda: None)

    def shown(self, app: str, now: int) -> Outcome:
        """Its window can be seen, or it is started with one."""

        def event() -> None:
            found = self._apps.get(app)
            if not found:
                found = self._apps[app] = _App(app, State.ENDED, True, True, self._now)
            found.window = found.visible = True
            found.for_work = False
            self._use(found)

        return self._after(now, event)

    def hidden(self, app: str, now: int) -> Outcome:
        """Its window is there, and nobody can see it: covered, minimised, on another workspace."""

        def event(found: _App) -> None:
            found.visible = False

        return self._about(app, now, event)

    def closed(self, app: str, now: int) -> Outcome:
        """Its window is gone, closed by the person or with the app's last screen."""

        def event(found: _App) -> None:
            if found.window:
                found.window = found.visible = False
                found.spent[Reason.GRACE] = 0

        return self._about(app, now, event)

    def claims(self, app: str, on: bool, now: int) -> Outcome:
        """The app says that it has a foreground service, or has none any more."""
        return self._about(app, now, lambda found: setattr(found, "claims", on))

    def sound(self, app: str, on: bool, now: int) -> Outcome:
        """It plays or has stopped playing, seen on the desktop's side."""
        return self._about(app, now, lambda found: setattr(found, "sound", on))

    def recording(self, app: str, on: bool, now: int) -> Outcome:
        """Camera, microphone or screen are in use by it, seen on the desktop's side."""
        return self._about(app, now, lambda found: setattr(found, "recording", on))

    def busy(self, app: str, on: bool, now: int) -> Outcome:
        """The desktop's side has begun something for it that must not break off: a question, a copy."""
        return self._about(app, now, lambda found: setattr(found, "busy", on))

    def allow(self, app: str, on: bool, now: int) -> Outcome:
        """The person lets this app run in the background, or no longer. Also for an app that does not run."""
        return self._after(now, lambda: self._allowed.add(app) if on else self._allowed.discard(app))

    def woken(self, app: str, wake: Wake, now: int) -> Outcome:
        """Something has come for it. Starts it without a window if it does not run."""

        def event() -> None:
            found = self._apps.get(app)
            if not found:
                found = self._apps[app] = _App(app, State.ENDED, False, False, self._now, for_work=True)
                # Only the person's use gives an app time of its own.
                found.spent = dict.fromkeys(LIMITED, math.inf)
            if wake is Wake.PRESSED:
                self._use(found)
            if found.work_until <= self._now:
                found.work_began = self._now
            until = self._now + self._ms("job" if wake is Wake.JOB else "woken")
            # One wake after another does not add up without end.
            latest = found.work_began + max(self._ms("job"), self._ms("woken"))
            found.work_until = min(max(found.work_until, until), latest)

        return self._after(now, event)

    def work_done(self, app: str, now: int) -> Outcome:
        """What it was woken for is over."""

        def event(found: _App) -> None:
            found.work_until = min(found.work_until, self._now)

        return self._about(app, now, event)

    def saved(self, app: str, ask: int, now: int) -> Outcome:
        """The app says that it has saved. An answer to an earlier request counts for nothing."""

        def event(found: _App) -> None:
            if found.state is State.SAVING and ask == found.ask:
                found.saved = True

        return self._about(app, now, event)

    def power(self, power: Power, now: int) -> Outcome:
        def event() -> None:
            self._power = power

        return self._after(now, event)

    def memory_short(self, now: int) -> Outcome:
        """Ends one app, if one can be spared. To be said again while memory is still short."""
        return self._after(now, self._spare_one)

    def stop(self, app: str, now: int) -> Outcome:
        """The person, or the helper, wants it ended. Nothing prevents that; it is still asked to save."""
        return self._about(app, now, lambda found: self._end(found, _Ending.STOP, Why.STOPPED))

    def stop_all(self, now: int) -> Outcome:
        """The person logs out."""

        def event() -> None:
            for found in list(self._apps.values()):
                self._end(found, _Ending.STOP, Why.STOPPED)

        return self._after(now, event)

    def gone(self, app: str, now: int) -> Outcome:
        """Its box has ended, by itself or by a fault. No change is given for it."""
        return self._after(now, lambda: self._apps.pop(app, None))

    # --- time ---

    def _ms(self, name: str) -> int:
        return self._times[self._power].ms(name)

    def _about(self, app: str, now: int, event: Callable[[_App], None]) -> Outcome:
        def known() -> None:
            # Looked up only now: what was due first may have ended it.
            if found := self._apps.get(app):
                event(found)

        return self._after(now, known)

    def _after(self, now: int, event: Callable[[], None]) -> Outcome:
        self._changes = []
        if self._pass_time(now):
            self._settle()
        event()
        self._settle()
        due = self._due()
        return Outcome(self._changes, None if due is None else now + max(0, due - self._now))

    def _pass_time(self, now: int) -> bool:
        """Moves our clock, never back and never past the next moment that was asked for: a clock that jumps
        brings one thing due, not all. True where something has come due."""
        step = passed = max(0, now - self._caller)
        self._caller = now
        due = self._due()
        if due is not None:
            step = min(step, max(0, due - self._now))
        for app in self._apps.values():
            self._charge(app, step)
        self._now += step
        if passed - step > JUMP:
            # The computer slept or stood still, and the apps with it: who was saving has its time anew.
            for app in self._apps.values():
                if app.state is State.SAVING:
                    app.save_until = self._now + self._ms("save")
            due = self._due()
        return due is not None and self._now >= due

    def _charge(self, app: _App, step: int) -> None:
        if app.state is State.SHOWN:
            app.used = self._now + step
        elif app.state is State.SAVING:
            # Or an app could stay awake by claiming something for a moment whenever it is asked to save.
            app.spent[Reason.CLAIM] += step
            app.spent[Reason.BUSY] += step
        elif app.state in RUNNING:
            reason = self._reason(app)
            if reason in COUNTS_AS_USE:
                app.used = self._now + step
            if reason in LIMITED:
                app.spent[reason] += step

    def _due(self) -> int | None:
        dues = (self._due_for(app) for app in self._apps.values())
        return min((due for due in dues if due is not None), default=None)

    def _due_for(self, app: _App) -> int | None:
        if app.state is State.SAVING:
            return app.save_until
        if app.state is State.FROZEN:
            # A window that is still there is a promise; only short memory breaks it.
            return None if app.window else app.used + self._ms("kept")
        if app.state in RUNNING:
            reason = self._reason(app)
            if reason is Reason.WORK:
                return app.work_until
            if reason in LIMITED:
                return self._now + self._limit(app, reason) - app.spent[reason]
        return None

    # --- the rules ---

    def _use(self, app: _App) -> None:
        app.used = self._now
        app.spent = _nothing_spent()

    def _limit(self, app: _App, reason: Reason) -> int:
        if reason is not Reason.GRACE:
            return self._ms(reason.value)
        if app.window:
            return self._ms("hidden")
        # Closed, and still heard or listening, without a service that says why: no time to go on with that.
        return 0 if app.sound or app.recording else self._ms("closed")

    def _reason(self, app: _App) -> Reason | None:
        # With its window closed, an app goes on only if it has a service, as on a phone.
        meant = app.window or app.claims
        left = {reason: app.spent[reason] < self._limit(app, reason) for reason in LIMITED}
        # Those without a limit first, so that nothing is spent beside them.
        reasons = (
            (Reason.RECORDING, app.recording and meant),
            (Reason.SOUND, app.sound and meant),
            (Reason.ALLOWED, app.claims and app.name in self._allowed),
            (Reason.WORK, app.work_until > self._now),
            (Reason.BUSY, app.busy and left[Reason.BUSY]),
            (Reason.CLAIM, app.claims and left[Reason.CLAIM]),
            (Reason.GRACE, left[Reason.GRACE]),
        )
        return next((reason for reason, holds in reasons if holds), None)

    def _settle(self) -> None:
        for app in list(self._apps.values()):
            self._settle_one(app)

    def _settle_one(self, app: _App) -> None:
        if app.state is State.SAVING and app.ending is _Ending.STOP:
            self._finish_saving(app)
            return
        if app.visible:
            self._move(app, State.SHOWN, Why.SEEN)
            return
        reason = self._reason(app)
        if app.state is State.FROZEN:
            if reason in THAWS:
                self._run(app, Why.WOKEN if reason is Reason.WORK else Why.ACTIVE)
            elif not app.window and self._now >= app.used + self._ms("kept"):
                self._end(app, _Ending.END, Why.UNUSED)
        elif app.state is State.SAVING:
            kept = reason in SPARES or (app.ending is _Ending.FREEZE and reason not in (None, Reason.GRACE))
            if kept:
                self._run(app, Why.ACTIVE)
            else:
                self._finish_saving(app)
        elif reason:
            self._run(app, self._why_running(app))
        elif app.for_work:
            self._end(app, _Ending.END, Why.WORK_DONE)
        else:
            self._save(app, _Ending.FREEZE, Why.CLAIM_SPENT if app.claims else Why.IDLE)

    def _why_running(self, app: _App) -> Why:
        if app.state is State.ENDED:
            return Why.WOKEN
        return Why.UNSEEN if app.window else Why.CLOSED

    def _run(self, app: _App, why: Why) -> None:
        if self._reason(app) in (Reason.SOUND, Reason.RECORDING, Reason.ALLOWED):
            # It may finish what it was at once this is over. Claims and requests give no such time anew.
            app.spent[Reason.GRACE] = 0
        self._move(app, State.HIDDEN if app.window else State.BACKGROUND, why)

    def _move(self, app: _App, state: State, why: Why, ask: int = 0) -> None:
        if app.state is state:
            return
        self._changes.append(Change(app.name, app.state, state, why, ask))
        app.state = state
        if state is State.ENDED:
            del self._apps[app.name]
        elif state is not State.FROZEN:
            app.saved = False

    def _save(self, app: _App, ending: _Ending, why: Why) -> None:
        self._asks += 1
        app.ask, app.ending, app.ending_why = self._asks, ending, why
        app.save_until = self._now + self._ms("save")
        self._move(app, State.SAVING, why, app.ask)

    def _finish_saving(self, app: _App) -> None:
        if not app.saved and self._now < app.save_until:
            return
        if app.ending is not _Ending.FREEZE:
            self._move(app, State.ENDED, app.ending_why)
        elif not app.window and self._now >= app.used + self._ms("kept"):
            self._move(app, State.ENDED, Why.UNUSED)
        else:
            self._move(app, State.FROZEN, Why.SAVED if app.saved else Why.NO_ANSWER)

    def _end(self, app: _App, ending: _Ending, why: Why) -> None:
        """What is saved is ended at once. All else is asked to save first, frozen or not."""
        if app.state is State.SAVING:
            # It has been asked, and keeps the time it was given.
            if ending.value > app.ending.value:
                app.ending, app.ending_why = ending, why
        elif app.state is State.FROZEN and app.saved:
            self._move(app, State.ENDED, why)
        else:
            self._save(app, ending, why)

    def _spare_one(self) -> None:
        apps = self._apps.values()
        ready = [app for app in apps if app.state is State.FROZEN and app.saved]
        if not ready:
            if any(app.state is State.SAVING and app.ending is not _Ending.FREEZE for app in apps):
                # One is on its way out already; its memory has yet to come back.
                return
            ready = [app for app in apps if self._can_be_spared(app)]
        if ready:
            # Frozen ones first, then those without a window, then the one unused for longest.
            first = min(ready, key=lambda app: (app.state is not State.FROZEN, app.window, app.used))
            self._end(first, _Ending.END, Why.MEMORY)

    def _can_be_spared(self, app: _App) -> bool:
        if app.state in (State.FROZEN, State.SAVING):
            return True
        return app.state in RUNNING and self._reason(app) in (None, Reason.CLAIM, Reason.GRACE)
