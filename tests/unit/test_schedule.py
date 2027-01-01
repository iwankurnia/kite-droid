from kitedroid import schedule, wakeup
from kitedroid.schedule import APART, DAY, LEAD, MINUTE, SECOND, World

WALL = 1_800_000_000_000
BOOT = 1_000_000


def at(after: int = 0, jumped: int = 0) -> tuple[int, int]:
    """The two clocks, `after` ms later; `jumped` is what the person's clock was set forward by."""
    return WALL + after + jumped, BOOT + after


def run(plan: schedule.Schedule, until: int, world: World | None = None) -> list[tuple[int, str, str]]:
    """Goes from one named moment to the next, as the helper's one timer does. Jobs end at once."""
    world = world or World()
    now, happened = 0, []
    while True:
        due = plan.due(at(now), world)
        for app, token in due.ring + due.start:
            happened.append((now, app, token))
        for app, token in due.start:
            plan.done(app, token, False, at(now))
        after = plan.due(at(now), world).again if due.start else due.again
        if after is None or after - BOOT > until:
            return happened
        now = max(now + 1, after - BOOT)


def test_an_exact_alarm_rings_at_its_time_and_the_app_is_started_before():
    plan = schedule.Schedule()
    plan.alarm("a", "t", at=WALL + MINUTE, wall=True, window=0, exact=True, now=at())
    first = plan.due(at(), World())
    assert first.again == BOOT + MINUTE - LEAD
    warm = plan.due(at(MINUTE - LEAD), World())
    assert warm.warm == ["a"] and not warm.ring and warm.again == BOOT + MINUTE
    assert plan.due(at(MINUTE), World()).ring == [("a", "t")] and plan.apps() == []


def test_without_the_permission_an_alarm_is_not_exact_and_rings_with_others():
    plan = schedule.Schedule()
    plan.alarm("a", "t", at=WALL + MINUTE, wall=True, window=0, exact=False, now=at())
    plan.alarm("b", "t", at=WALL + 90 * SECOND, wall=True, window=0, exact=True, now=at())
    # It may be late, so it comes when we are awake for the other one: here for its start, just before.
    assert run(plan, DAY) == [(90 * SECOND - LEAD, "a", "t"), (90 * SECOND, "b", "t")]


def test_a_clock_set_forward_rings_a_wall_alarm_and_not_an_elapsed_one():
    plan = schedule.Schedule()
    plan.alarm("a", "wall", at=WALL + DAY, wall=True, window=0, exact=True, now=at())
    plan.alarm("b", "elapsed", at=BOOT + DAY, wall=False, window=0, exact=True, now=at())
    assert plan.due(at(SECOND, jumped=2 * DAY), World()).ring == [("a", "wall")]


def test_what_was_missed_rings_once():
    plan = schedule.Schedule()
    plan.alarm("a", "t", at=WALL + MINUTE, wall=True, every=MINUTE, now=at())
    assert plan.due(at(10 * 60 * MINUTE), World()).ring == [("a", "t")]
    assert plan.due(at(10 * 60 * MINUTE), World()).ring == []


def test_an_app_with_nothing_on_the_screen_is_not_woken_again_at_once():
    plan = schedule.Schedule()
    plan.alarm("a", "t", at=WALL, wall=True, every=MINUTE, now=at())
    assert [when for when, *_ in run(plan, 40 * MINUTE)] == [0, APART, 2 * APART]
    for number in range(3):
        plan.alarm("b", str(number), at=WALL + number, wall=True, window=0, exact=True, now=at())
    assert [when for when, app, _ in run(plan, 5 * MINUTE) if app == "b"] == [0, MINUTE, MINUTE]


def test_five_apps_with_jobs_every_quarter_of_an_hour_cause_one_wake_up():
    plan = schedule.Schedule()
    for number in range(5):
        # Scheduled a minute after each other, and free to run in the last ten minutes of each period.
        plan.job(f"app{number}", "j", every=15 * MINUTE, flex=10 * MINUTE, now=at(number * MINUTE))
    happened = run(plan, 40 * MINUTE, World(on_battery=True))
    assert len(happened) == 10 and len({when for when, *_ in happened}) == 2, happened


def test_jobs_wait_for_the_network_the_charger_and_rest_and_back_off():
    plan = schedule.Schedule()
    plan.job("a", "net", network="any", now=at())
    plan.job("b", "power", charging=True, idle=True, now=at())
    offline = World(connected=False, on_battery=True)
    assert plan.due(at(), offline).start == [] and plan.waits_for_the_world(offline, at())
    assert plan.due(at(), World(on_battery=True)).start == [("a", "net")]
    assert plan.due(at(), World(connected=False)).stop == [("a", "net")]
    plan.done("a", "net", True, at())
    assert plan.due(at(29 * SECOND), World()).start == []
    # An app that was just woken waits; one that is shown does not.
    assert plan.due(at(30 * SECOND), World(shown=frozenset({"a"}))).start == [("a", "net")]


def test_a_job_with_a_deadline_runs_then_whatever_is_missing_but_not_in_saving_mode_unseen():
    plan = schedule.Schedule()
    plan.job("a", "j", network="any", deadline=MINUTE, now=at())
    assert plan.due(at(), World(connected=False)).again == BOOT + MINUTE
    assert plan.due(at(MINUTE), World(connected=False)).start == [("a", "j")]
    plan.job("b", "j", now=at())
    assert plan.due(at(DAY), World(saving=True)).start == []
    assert plan.due(at(DAY), World(saving=True, shown=frozenset({"b"}))).start == [("b", "j")]


def test_a_deadline_of_now_again_and_again_does_not_keep_an_app_awake():
    plan = schedule.Schedule()
    world, now, started = World(), 0, []
    while now < 40 * MINUTE:
        plan.job("a", "j", deadline=1, network="any", now=at(now))
        due = plan.due(at(now), world)
        if due.start:
            started.append(now)
            plan.done("a", "j", False, at(now))
        now += SECOND
    assert started == [0, APART, 2 * APART]


def test_a_passed_deadline_in_saving_mode_waits_and_asks_for_no_moment():
    plan = schedule.Schedule()
    plan.job("a", "j", network="any", deadline=MINUTE, now=at())
    due = plan.due(at(DAY), World(saving=True, connected=False))
    assert due.start == [] and due.again is None


def test_numbers_are_bounded_and_so_is_how_much_an_app_may_plan():
    plan = schedule.Schedule()
    for number in range(500):
        plan.alarm("a", str(number), at=2**62, wall=True, every=1, now=at())
        plan.job("a", str(number), delay=-5, every=1, backoff=0, now=at())
    kept = plan.dump("a", at(), "x")
    assert len(kept["alarms"]) == schedule.ALARMS_AT_MOST and len(kept["jobs"]) == schedule.JOBS_AT_MOST
    assert kept["alarms"][0]["due"] == WALL + schedule.AHEAD_AT_MOST and kept["alarms"][0]["every"] == MINUTE
    assert kept["jobs"][0]["every"] == APART and kept["jobs"][0]["backoff"] == schedule.BACKOFF_AT_LEAST


def test_the_plan_holds_over_a_restart_and_a_damaged_one_costs_only_itself():
    plan = schedule.Schedule()
    plan.alarm("a", "wall", at=WALL + DAY, wall=True, window=0, exact=True, now=at())
    plan.alarm("a", "elapsed", at=BOOT + DAY, wall=False, window=0, exact=True, now=at())
    plan.job("a", "kept", delay=DAY, persisted=True, now=at())
    plan.job("a", "gone", delay=DAY, now=at())
    kept = plan.dump("a", at(), "one")
    # An hour later, with a boot clock that has started again.
    later = (WALL + 60 * MINUTE, 5000)
    other = schedule.Schedule()
    other.load("a", kept, later, "two")
    assert other.wake_times(later, World()) == WALL + DAY - LEAD
    assert [job["token"] for job in other.dump("a", later, "two")["jobs"]] == ["kept"]
    for damaged in (None, [], {"boot": "two"}, kept | {"alarms": [{"token": 1}]}):
        try:
            other.load("b", damaged, later, "two")
        except ValueError:
            pass
        else:
            raise AssertionError(damaged)
    assert other.apps() == ["a"]


def test_listeners_and_running_jobs_go_with_the_process_and_a_job_has_ten_minutes():
    plan = schedule.Schedule()
    plan.alarm("a", "live", at=WALL + DAY, wall=True, live=True, now=at())
    plan.job("a", "j", now=at())
    assert plan.due(at(), World()).start == [("a", "j")]
    assert plan.dump("a", at(), "x")["alarms"] == []
    assert plan.due(at(schedule.RUN_AT_MOST), World()).stop == [("a", "j")] and plan.running("a") == []
    # Stopped, it says that it wants no other try.
    plan.done("a", "j", False, at(schedule.RUN_AT_MOST))
    plan.ended("a", at(DAY))
    assert plan.apps() == []


def test_a_periodic_job_runs_once_in_each_period_even_where_it_may_run_in_all_of_it():
    plan = schedule.Schedule()
    plan.job("a", "j", every=APART, now=at())
    # Shown, so nothing spaces it: only its period does.
    assert [when for when, *_ in run(plan, 50 * MINUTE, World(shown=frozenset({"a"})))] == [
        0,
        APART,
        2 * APART,
        3 * APART,
    ]


def test_one_app_cannot_name_what_another_has_planned():
    plan = schedule.Schedule()
    plan.alarm("a", "t", at=WALL + DAY, wall=True, now=at())
    plan.unschedule("b", "t", jobs=False)
    plan.unschedule("b", "", jobs=False)
    plan.done("b", "t", False, at())
    assert plan.apps() == ["a"]


def test_the_timer_of_systemd_is_there_only_while_something_is_planned(tmp_path):
    calls = tmp_path / "calls"
    command = tmp_path / "systemctl"
    command.write_text(f'#!/bin/sh\necho "$*" >> {calls}\n')
    command.chmod(0o755)
    units = tmp_path / "units"
    timer = units / wakeup.TIMER
    wake = wakeup.Wakeup(units, str(command))
    wake.sync(None)
    assert not calls.exists() and not units.exists()
    wake.sync(WALL + 5)
    assert "OnCalendar=2027-01-15 08:00:00.005 UTC" in timer.read_text()
    assert "kite-droid wake" in (units / wakeup.SERVICE).read_text()
    told = calls.read_text()
    wake.sync(WALL + 5)
    assert calls.read_text() == told, "nothing changed, so systemd is not told"
    wake.sync(None)
    assert list(units.iterdir()) == [] and "disable --now" in calls.read_text()
    # Where it fails, the helper learns that it has to stay.
    command.write_text("#!/bin/sh\nexit 1\n")
    wake.sync(WALL)
    assert not wake.works
