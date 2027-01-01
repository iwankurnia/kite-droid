"""The rules of docs/life.md: every way from one state to another, apps that try to stay awake, strange orders
of events, and a clock that jumps."""

import random

import pytest
from kitedroid.life_rules import (
    DEFAULTS,
    Change,
    Power,
    Reason,
    Rules,
    State,
    Times,
    Wake,
    Why,
)

SHOWN, HIDDEN, BACKGROUND = State.SHOWN, State.HIDDEN, State.BACKGROUND
SAVING, FROZEN, ENDED = State.SAVING, State.FROZEN, State.ENDED
MINUTE = 60
HOUR = 60 * MINUTE


class Helper:
    """Does what the real one will: one timer, set to what the last outcome said. Its apps save at once, apart
    from those in `slow`."""

    def __init__(self, start=1_000_000, **more):
        self.now = start
        self.rules = Rules(start, **more)
        self.again = None
        self.changes: list[Change] = []
        self.slow = set()
        self.calls = 0

    def tell(self, event, *words):
        self.take(getattr(self.rules, event)(*words, self.now))

    def take(self, outcome):
        self.again = outcome.again
        assert self.again is None or self.again > self.now
        self.changes += outcome.changes
        for change in outcome.changes:
            if change.now is SAVING and change.app not in self.slow:
                self.tell("saved", change.app, change.ask)

    def wait(self, seconds):
        until = self.now + round(seconds * 1000)
        while self.again is not None and self.again <= until:
            self.now = self.again
            self.calls += 1
            self.take(self.rules.tick(self.now))
        self.now = until

    def state(self, app="a"):
        return self.rules.state(app)

    def seen(self, app="a"):
        """The states it has gone through since the last time this was asked."""
        mine = [change.now for change in self.changes if change.app == app]
        self.changes = [change for change in self.changes if change.app != app]
        return mine

    def last(self):
        return self.changes[-1]


@pytest.fixture
def helper():
    return Helper()


def frozen(helper, app="a", window=True):
    helper.tell("shown", app)
    helper.tell("hidden" if window else "closed", app)
    helper.wait(MINUTE)
    assert helper.state(app) is FROZEN
    helper.seen(app)


# --- from state to state ---


def test_an_app_starts_shown_and_needs_no_timer(helper):
    helper.tell("shown", "a")
    assert helper.changes == [Change("a", ENDED, SHOWN, Why.SEEN)]
    assert helper.again is None


def test_a_hidden_app_goes_on_then_saves_and_is_frozen(helper):
    helper.tell("shown", "a")
    helper.tell("hidden", "a")
    helper.wait(59.9)
    assert helper.seen() == [SHOWN, HIDDEN]
    helper.wait(0.1)
    assert helper.seen() == [SAVING, FROZEN]


def test_a_closed_app_is_frozen_sooner(helper):
    helper.tell("shown", "a")
    helper.tell("closed", "a")
    helper.wait(9.9)
    assert helper.state() is BACKGROUND
    helper.wait(0.1)
    assert helper.state() is FROZEN


def test_closing_a_hidden_window_gives_it_ten_seconds_anew(helper):
    helper.tell("shown", "a")
    helper.tell("hidden", "a")
    helper.wait(55)
    helper.tell("closed", "a")
    helper.wait(9.9)
    assert helper.state() is BACKGROUND
    helper.wait(0.1)
    assert helper.state() is FROZEN


@pytest.mark.parametrize("window", [True, False])
def test_a_frozen_app_is_shown_again(helper, window):
    frozen(helper, window=window)
    helper.tell("shown", "a")
    assert helper.seen() == [SHOWN]


def test_a_frozen_app_without_a_window_is_ended_after_half_an_hour(helper):
    frozen(helper, window=False)
    helper.wait(28 * MINUTE)
    assert helper.state() is FROZEN
    helper.wait(2 * MINUTE)
    assert helper.seen() == [ENDED]
    assert helper.again is None


def test_a_window_that_is_still_there_keeps_its_app(helper):
    frozen(helper)
    assert helper.again is None
    helper.wait(100 * HOUR)
    assert helper.state() is FROZEN


def test_shown_while_it_saves_it_simply_goes_on(helper):
    helper.slow.add("a")
    helper.tell("shown", "a")
    helper.tell("hidden", "a")
    helper.wait(62)
    assert helper.state() is SAVING
    helper.tell("shown", "a")
    helper.wait(MINUTE)
    assert helper.state() is SHOWN


# --- saving ---


def test_an_app_that_does_not_answer_has_five_seconds(helper):
    helper.slow.add("a")
    helper.tell("shown", "a")
    helper.tell("hidden", "a")
    helper.wait(64.9)
    assert helper.state() is SAVING
    helper.wait(0.1)
    assert helper.last() == Change("a", SAVING, FROZEN, Why.NO_ANSWER)


def test_what_was_frozen_unsaved_is_asked_again_before_its_end(helper):
    helper.slow.add("a")
    helper.tell("shown", "a")
    helper.tell("closed", "a")
    helper.wait(MINUTE)
    helper.seen()
    helper.wait(29 * MINUTE)
    assert helper.seen() == [SAVING]
    helper.wait(5)
    assert helper.seen() == [ENDED]


def test_an_answer_to_an_earlier_request_counts_for_nothing(helper):
    helper.slow.add("a")
    helper.tell("shown", "a")
    helper.tell("hidden", "a")
    helper.wait(61)
    first = helper.last().ask
    helper.tell("shown", "a")
    helper.tell("hidden", "a")
    helper.wait(61)
    second = helper.last().ask
    assert first and second != first
    helper.tell("saved", "a", first)
    assert helper.state() is SAVING
    helper.tell("saved", "a", second)
    assert helper.state() is FROZEN


def test_saying_saved_unasked_does_nothing(helper):
    helper.slow.add("a")
    helper.tell("shown", "a")
    helper.tell("saved", "a", 0)
    helper.tell("hidden", "a")
    helper.tell("saved", "a", 1)
    helper.wait(61)
    assert helper.state() is SAVING


# --- reasons to go on ---


def test_music_goes_on_after_its_window_is_closed_and_ends_after_it(helper):
    helper.tell("shown", "a")
    helper.tell("claims", "a", True)
    helper.tell("sound", "a", True)
    helper.tell("closed", "a")
    helper.wait(5 * HOUR)
    assert helper.seen() == [SHOWN, BACKGROUND]
    assert helper.rules.reason("a") is Reason.SOUND
    assert helper.again is None
    helper.tell("sound", "a", False)
    helper.tell("claims", "a", False)
    helper.wait(10)
    assert helper.state() is FROZEN
    helper.wait(29 * MINUTE)
    assert helper.state() is FROZEN
    helper.wait(MINUTE)
    assert helper.state() is ENDED


def test_gaps_in_the_music_are_covered_by_the_claim(helper):
    helper.tell("shown", "a")
    helper.tell("claims", "a", True)
    helper.tell("closed", "a")
    for _ in range(50):
        helper.tell("sound", "a", True)
        helper.wait(4 * MINUTE)
        helper.tell("sound", "a", False)
        helper.wait(20)
    assert helper.seen() == [SHOWN, BACKGROUND]


def test_sound_behind_other_windows_goes_on_without_a_service(helper):
    helper.tell("shown", "a")
    helper.tell("sound", "a", True)
    helper.tell("hidden", "a")
    helper.wait(HOUR)
    assert helper.state() is HIDDEN


@pytest.mark.parametrize("what", ["sound", "recording"])
def test_closing_the_window_ends_sound_and_recording_that_no_service_explains(helper, what):
    helper.slow.add("a")
    helper.tell("shown", "a")
    helper.tell(what, "a", True)
    helper.tell("closed", "a")
    assert helper.seen() == [SHOWN, SAVING]
    helper.wait(5)
    assert helper.state() is FROZEN


def test_a_service_that_comes_while_it_saves_still_counts(helper):
    helper.slow.add("a")
    helper.tell("shown", "a")
    helper.tell("sound", "a", True)
    helper.tell("closed", "a")
    helper.wait(1)
    helper.tell("claims", "a", True)
    helper.wait(HOUR)
    assert helper.seen() == [SHOWN, SAVING, BACKGROUND]


def test_a_call_goes_on(helper):
    helper.tell("shown", "a")
    helper.tell("claims", "a", True)
    helper.tell("recording", "a", True)
    helper.tell("closed", "a")
    helper.wait(3 * HOUR)
    assert helper.rules.reason("a") is Reason.RECORDING


def test_what_the_desktop_is_in_the_middle_of_is_not_broken_off_but_not_waited_for_without_end(helper):
    helper.tell("shown", "a")
    helper.tell("busy", "a", True)
    helper.tell("hidden", "a")
    helper.wait(10 * MINUTE)
    assert helper.state() is HIDDEN
    helper.wait(MINUTE)
    assert helper.state() is FROZEN


def test_an_allowed_app_runs_as_long_as_it_has_its_service(helper):
    helper.tell("allow", "a", True)
    helper.tell("shown", "a")
    helper.tell("claims", "a", True)
    helper.tell("closed", "a")
    helper.wait(100 * HOUR)
    assert helper.rules.reason("a") is Reason.ALLOWED
    assert helper.again is None
    helper.tell("claims", "a", False)
    helper.wait(10)
    assert helper.state() is FROZEN


def test_allowed_without_a_service_it_is_frozen_like_any_other(helper):
    helper.tell("allow", "a", True)
    frozen(helper)


def test_taking_the_yes_back_leaves_it_the_usual_time(helper):
    helper.tell("allow", "a", True)
    helper.tell("shown", "a")
    helper.tell("claims", "a", True)
    helper.tell("closed", "a")
    helper.wait(HOUR)
    helper.tell("allow", "a", False)
    assert helper.rules.reason("a") is Reason.CLAIM
    helper.wait(31 * MINUTE)
    assert helper.state() is FROZEN


# --- apps that want to stay awake by their own word ---


def claiming(helper):
    helper.tell("shown", "a")
    helper.tell("claims", "a", True)
    helper.tell("closed", "a")


def test_a_service_for_ever_runs_half_an_hour(helper):
    claiming(helper)
    helper.wait(30 * MINUTE)
    assert helper.state() is BACKGROUND
    helper.wait(10)
    assert helper.changes[-2].why is Why.CLAIM_SPENT
    assert helper.state() is FROZEN
    helper.wait(25 * MINUTE)
    assert helper.state() is FROZEN


def test_the_persons_yes_brings_it_back(helper):
    claiming(helper)
    helper.wait(31 * MINUTE)
    helper.seen()
    helper.tell("allow", "a", True)
    assert helper.seen() == [BACKGROUND]


def test_a_service_ended_and_begun_again_gets_no_new_time(helper):
    claiming(helper)
    for _ in range(40):
        helper.wait(MINUTE)
        helper.tell("claims", "a", False)
        helper.tell("claims", "a", True)
    assert helper.state() is FROZEN


@pytest.mark.parametrize("what", ["claims", "busy"])
def test_a_moment_now_and_then_does_not_keep_it_awake(helper, what):
    """Each time just before it would be asked to save, and while it is asked."""
    helper.slow.add("a")
    helper.tell("shown", "a")
    helper.tell("closed", "a")
    for _ in range(3000):
        if helper.state() is FROZEN:
            break
        helper.wait(4)
        helper.tell(what, "a", True)
        helper.tell(what, "a", False)
    assert helper.state() is FROZEN
    assert helper.now < 1_000_000 + 1000 * 31 * MINUTE


def test_only_the_person_gives_new_time(helper):
    claiming(helper)
    helper.wait(25 * MINUTE)
    helper.tell("woken", "a", Wake.EVENT)
    helper.wait(6 * MINUTE)
    assert helper.state() is FROZEN
    helper.tell("woken", "a", Wake.PRESSED)
    helper.wait(20 * MINUTE)
    assert helper.state() is BACKGROUND


def test_more_time_by_plugging_in_does_not_wake_a_frozen_app():
    helper = Helper(power=Power.BATTERY)
    claiming(helper)
    helper.wait(11 * MINUTE)
    assert helper.state() is FROZEN
    helper.tell("power", Power.MAINS)
    assert helper.state() is FROZEN


# --- waking ---


@pytest.mark.parametrize("window, awake", [(True, HIDDEN), (False, BACKGROUND)])
def test_a_frozen_app_wakes_for_an_event_and_sleeps_again(helper, window, awake):
    frozen(helper, window=window)
    helper.tell("woken", "a", Wake.EVENT)
    helper.wait(29)
    assert helper.seen() == [awake]
    helper.wait(1)
    assert helper.seen() == [SAVING, FROZEN]


def test_waking_does_not_put_off_the_end_of_an_unused_app(helper):
    frozen(helper, window=False)
    for _ in range(3):
        helper.wait(10 * MINUTE)
        helper.tell("woken", "a", Wake.EVENT)
    helper.wait(MINUTE)
    assert helper.state() is ENDED


@pytest.mark.parametrize("wake, seconds", [(Wake.EVENT, 30), (Wake.JOB, 10 * MINUTE)])
def test_an_app_started_for_work_is_ended_after_it(helper, wake, seconds):
    helper.tell("woken", "a", wake)
    assert helper.changes == [Change("a", ENDED, BACKGROUND, Why.WOKEN)]
    helper.tell("claims", "a", True)
    helper.wait(seconds - 1)
    assert helper.seen() == [BACKGROUND]
    helper.wait(1)
    assert helper.seen() == [SAVING, ENDED]


def test_work_that_is_over_sooner_ends_sooner(helper):
    helper.tell("woken", "a", Wake.JOB)
    helper.wait(3)
    helper.tell("work_done", "a")
    assert helper.last() == Change("a", SAVING, ENDED, Why.WORK_DONE)


def test_wakes_in_a_row_do_not_add_up(helper):
    helper.tell("woken", "a", Wake.EVENT)
    for _ in range(100):
        helper.wait(10)
        if helper.state() is ENDED:
            break
        helper.tell("woken", "a", Wake.EVENT)
    assert helper.now <= 1_000_000 + 1000 * (10 * MINUTE + 10)


def test_an_alarm_that_rings_goes_on_ringing(helper):
    helper.tell("woken", "a", Wake.EVENT)
    helper.tell("claims", "a", True)
    helper.tell("sound", "a", True)
    helper.wait(5 * MINUTE)
    assert helper.state() is BACKGROUND


def test_an_app_started_for_work_and_then_shown_is_an_app_like_any_other(helper):
    helper.tell("woken", "a", Wake.EVENT)
    helper.tell("shown", "a")
    helper.tell("closed", "a")
    helper.wait(MINUTE)
    assert helper.state() is FROZEN


# --- short memory ---


def test_short_memory_ends_one_at_a_time_windows_last_and_the_longest_unused_first(helper):
    for app, window in (("window", True), ("old", False), ("new", False)):
        frozen(helper, app, window)
    helper.tell("shown", "here")
    ended = []
    for _ in range(5):
        helper.changes.clear()
        helper.tell("memory_short")
        ended += [(change.app, change.why) for change in helper.changes]
    assert ended == [("old", Why.MEMORY), ("new", Why.MEMORY), ("window", Why.MEMORY)]
    assert helper.state("here") is SHOWN


def test_short_memory_also_takes_what_runs_only_by_its_own_word(helper):
    claiming(helper)
    helper.tell("memory_short")
    assert helper.seen() == [SHOWN, BACKGROUND, SAVING, ENDED]


@pytest.mark.parametrize("what", ["sound", "recording", "busy"])
def test_short_memory_leaves_what_the_person_hears_or_waits_for(helper, what):
    claiming(helper)
    helper.tell(what, "a", True)
    helper.tell("memory_short")
    assert helper.state() is BACKGROUND


def test_short_memory_leaves_an_allowed_app(helper):
    helper.tell("allow", "a", True)
    claiming(helper)
    helper.tell("memory_short")
    assert helper.state() is BACKGROUND


def test_short_memory_waits_for_the_one_that_is_saving(helper):
    helper.slow |= {"a", "b"}
    for app in ("a", "b"):
        helper.tell("shown", app)
        helper.tell("hidden", app)
    helper.tell("memory_short")
    helper.tell("memory_short")
    assert (helper.state("a"), helper.state("b")) == (SAVING, HIDDEN)
    helper.tell("claims", "a", True)
    helper.wait(5)
    assert helper.state("a") is ENDED


def test_short_memory_thaws_only_one_to_have_it_save(helper):
    helper.slow |= {"a", "b"}
    for app in ("a", "b"):
        helper.tell("shown", app)
        helper.tell("hidden", app)
    helper.wait(2 * MINUTE)
    assert helper.state("a") is helper.state("b") is FROZEN
    helper.tell("memory_short")
    helper.tell("memory_short")
    assert (helper.state("a"), helper.state("b")) == (SAVING, FROZEN)


def test_shown_again_it_is_spared_after_all(helper):
    helper.slow.add("a")
    helper.tell("shown", "a")
    helper.tell("hidden", "a")
    helper.tell("memory_short")
    helper.tell("shown", "a")
    helper.wait(MINUTE)
    assert helper.state() is SHOWN


# --- stopping ---


def test_a_stopped_app_saves_and_nothing_holds_it(helper):
    helper.slow.add("a")
    helper.tell("allow", "a", True)
    helper.tell("shown", "a")
    helper.tell("claims", "a", True)
    helper.tell("sound", "a", True)
    helper.tell("stop", "a")
    helper.tell("woken", "a", Wake.EVENT)
    helper.tell("shown", "a")
    helper.wait(5)
    assert helper.seen() == [SHOWN, SAVING, ENDED]


def test_logging_out_asks_all_at_once_and_takes_five_seconds_at_most(helper):
    frozen(helper, "saved")
    helper.slow |= {"a", "b"}
    for app in ("a", "b"):
        helper.tell("shown", app)
    helper.tell("stop_all")
    assert helper.seen("saved") == [ENDED]
    helper.wait(5)
    assert helper.seen("a") == helper.seen("b") == [SHOWN, SAVING, ENDED]


def test_a_box_that_ended_is_forgotten(helper):
    frozen(helper)
    helper.tell("gone", "a")
    assert helper.state() is ENDED
    assert not helper.changes
    helper.tell("shown", "a")
    assert helper.last().was is ENDED


# --- power and times ---


@pytest.mark.parametrize("power, seconds", [(Power.MAINS, 60), (Power.BATTERY, 30), (Power.SAVING, 10)])
def test_a_hidden_app_rests_sooner_on_battery(power, seconds):
    helper = Helper(power=power)
    helper.tell("shown", "a")
    helper.tell("hidden", "a")
    helper.wait(seconds - 0.1)
    assert helper.state() is HIDDEN
    helper.wait(0.1)
    assert helper.state() is FROZEN


def test_unplugging_counts_for_what_is_hidden_already(helper):
    helper.tell("shown", "a")
    helper.tell("hidden", "a")
    helper.wait(40)
    helper.tell("power", Power.BATTERY)
    assert helper.state() is FROZEN


def test_times_are_settings():
    helper = Helper(times={Power.MAINS: Times(hidden=3)})
    helper.tell("shown", "a")
    helper.tell("hidden", "a")
    helper.wait(3)
    assert helper.state() is FROZEN


@pytest.mark.parametrize("wrong", [-1, float("nan"), float("inf"), "60", True, None])
def test_a_time_that_is_none_is_refused(wrong):
    with pytest.raises(ValueError, match="hidden"):
        Times(hidden=wrong)


@pytest.mark.parametrize("name", ["save", "woken", "job"])
def test_an_app_always_has_time_to_save_and_to_work(name):
    with pytest.raises(ValueError, match="second at least"):
        Times(**{name: 0})


# --- the clock ---


def test_a_jump_ahead_still_leaves_time_to_save(helper):
    """As if the clock had gone on while the computer slept."""
    helper.slow.add("a")
    helper.tell("shown", "a")
    helper.tell("hidden", "a")
    helper.now += 8 * HOUR * 1000
    helper.take(helper.rules.tick(helper.now))
    assert helper.seen() == [SHOWN, HIDDEN, SAVING]
    assert helper.again == helper.now + 5000


@pytest.mark.parametrize("stop", [False, True])
def test_a_jump_while_it_saves_gives_it_its_time_anew(helper, stop):
    helper.slow.add("a")
    helper.tell("shown", "a")
    helper.tell("hidden", "a")
    helper.wait(61)
    if stop:
        helper.tell("stop", "a")
    helper.now += 8 * HOUR * 1000
    helper.take(helper.rules.tick(helper.now))
    helper.wait(4.9)
    assert helper.state() is SAVING
    helper.wait(0.1)
    assert helper.state() is (ENDED if stop else FROZEN)


def test_a_jump_brings_one_thing_due_and_not_all(helper):
    frozen(helper, "a", window=False)
    helper.wait(5 * MINUTE)
    frozen(helper, "b", window=False)
    helper.now += 8 * HOUR * 1000
    helper.take(helper.rules.tick(helper.now))
    assert (helper.state("a"), helper.state("b")) == (ENDED, FROZEN)


def test_a_clock_that_goes_back_stands_still(helper):
    helper.tell("shown", "a")
    helper.tell("hidden", "a")
    helper.wait(30)
    helper.take(helper.rules.tick(helper.now))
    helper.now -= HOUR * 1000
    helper.take(helper.rules.tick(helper.now))
    assert helper.again == helper.now + 30_000
    helper.wait(30)
    assert helper.state() is FROZEN


def test_asking_too_early_does_no_harm(helper):
    helper.tell("shown", "a")
    helper.tell("hidden", "a")
    for _ in range(59):
        helper.now += 1000
        helper.take(helper.rules.tick(helper.now))
    assert helper.state() is HIDDEN
    helper.wait(1)
    assert helper.state() is FROZEN


# --- strange orders, and many at once ---


@pytest.mark.parametrize(
    "event, words",
    [
        ("hidden", ()),
        ("closed", ()),
        ("claims", (True,)),
        ("sound", (True,)),
        ("recording", (True,)),
        ("busy", (True,)),
        ("saved", (1,)),
        ("work_done", ()),
        ("stop", ()),
        ("gone", ()),
    ],
)
def test_an_event_of_an_app_that_does_not_run_is_passed_over(helper, event, words):
    helper.tell(event, "a", *words)
    assert not helper.changes
    assert helper.again is None


def test_said_twice_nothing_happens_twice(helper):
    for event in ("shown", "hidden"):
        helper.tell(event, "a")
        helper.tell(event, "a")
    helper.wait(30)
    helper.tell("hidden", "a")
    helper.wait(30)
    assert helper.seen() == [SHOWN, HIDDEN, SAVING, FROZEN]


def test_a_hundred_apps_rest_without_a_timer(helper):
    for number in range(100):
        helper.tell("shown", str(number))
        helper.tell("hidden", str(number))
    helper.wait(HOUR)
    assert all(helper.state(str(number)) is FROZEN for number in range(100))
    assert helper.again is None
    # All were due at the same moment.
    assert helper.calls == 1


def test_one_app_does_not_change_anothers_time(helper):
    helper.tell("shown", "a")
    helper.tell("hidden", "a")
    for _ in range(59):
        helper.wait(1)
        helper.tell("shown", "b")
        helper.tell("claims", "b", True)
        helper.tell("stop", "b")
    assert helper.state() is HIDDEN
    helper.wait(1)
    assert helper.state() is FROZEN


@pytest.mark.parametrize("seed", range(40))
def test_whatever_happens(seed):
    """Nothing is frozen or ended that was not asked to save since it last ran, no change is out of turn, and
    left alone, all comes to rest."""
    chance = random.Random(seed)
    helper = Helper(power=chance.choice(list(Power)))
    apps = ["a", "b", "c", "d"]
    helper.slow = set(apps[:2])
    simple = ("shown", "hidden", "closed", "work_done", "stop", "gone")
    switches = ("claims", "sound", "recording", "busy", "allow")
    now, asked = dict.fromkeys(apps, ENDED), dict.fromkeys(apps, False)

    def check():
        for change in helper.changes:
            assert change.was is now[change.app]
            assert change.now is not change.was
            if change.now in (FROZEN, ENDED):
                assert asked[change.app]
            asked[change.app] = change.now in (SAVING, FROZEN)
            assert bool(change.ask) == (change.now is SAVING)
            now[change.app] = change.now
        helper.changes.clear()

    for _ in range(400):
        app = chance.choice(apps)
        kind = chance.random()
        if kind < 0.35:
            event = chance.choice(simple)
            helper.tell(event, app)
            if event == "gone":
                check()
                now[app], asked[app] = ENDED, False
        elif kind < 0.7:
            helper.tell(chance.choice(switches), app, chance.random() < 0.5)
        elif kind < 0.8:
            helper.tell("woken", app, chance.choice(list(Wake)))
        elif kind < 0.85:
            helper.tell("saved", app, chance.randrange(300))
        elif kind < 0.9:
            helper.tell("power", chance.choice(list(Power)))
        elif kind < 0.95:
            helper.tell("memory_short")
        else:
            helper.now += chance.choice((-HOUR, HOUR)) * 1000
            helper.take(helper.rules.tick(helper.now))
        check()
        helper.wait(chance.choice((0, 0.001, 1, 7, 70, 2000)))
        check()
        assert all(helper.state(app) is now[app] for app in apps)
    for app in apps:
        helper.tell("closed", app)
        for what in ("sound", "recording", "allow"):
            helper.tell(what, app, False)
    helper.wait(2 * HOUR)
    check()
    assert set(now.values()) == {ENDED}
    assert helper.again is None


def test_the_usual_times_are_those_in_the_document():
    """docs/life.md names them for the owner: change both together."""
    assert DEFAULTS[Power.MAINS] == Times(60, 10, 1800, 600, 30, 600, 5, 1800)
    assert DEFAULTS[Power.BATTERY] == Times(30, 10, 600, 600, 30, 600, 5, 1800)
    assert DEFAULTS[Power.SAVING] == Times(10, 10, 300, 600, 30, 600, 5, 1800)
