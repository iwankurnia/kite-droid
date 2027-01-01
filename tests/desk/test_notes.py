"""What the desktop is given of an app's notifications: words cut and escaped, keys that name only the app's
own, ten a second and not too many at once, and a press that reaches the one it was on."""

import sys
from pathlib import Path
from unittest import mock

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "host"))
from kitedroid import notifications
from kitedroid.notifications import Button, Note

APP, OTHER = "org.example.one", "org.example.two"


class Server:
    def __init__(self, capabilities=("actions", "body-markup")) -> None:
        self.capabilities = frozenset(capabilities)
        self.sent: list[tuple] = []
        self.closed: list[int] = []
        self.last = 0
        self.held: list = []
        self.holding = False

    def listen(self, signal) -> None:
        self.signal = signal

    def notify(self, words, done) -> None:
        self.sent.append(words)
        number = words[1]
        if not number:
            self.last += 1
            number = self.last
        if self.holding:
            self.held.append(lambda: done(number))
        else:
            done(number)

    def close(self, number) -> None:
        self.closed.append(number)

    def end(self) -> None:
        self.ended = True


class World:
    def __init__(self, **how) -> None:
        self.server, self.now, self.timers, self.presses = Server(**how), 0.0, [], []
        self.changes = []
        self.notes = notifications.Notes(
            lambda: self.server,
            lambda *got: self.presses.append(got),
            lambda: self.now,
            self.timer,
            lambda all_gone: self.changes.append(all_gone),
        )

    def timer(self, seconds, then):
        self.timers.append((seconds, then))
        return lambda: None


def test_words_are_cut_cleaned_and_escaped():
    world = World()
    button = Button("<i>yes\x1b\nno" * 20)
    note = Note("<b>hi</b>\n\u202egnp.exe" + "x" * 2000, "a <a href=x>&</a>\x07\n" + "y" * 5000)
    world.notes.post(APP, "Our\nName", "1:", Note(note.title, note.text, buttons=(button,) * 5))
    name, _, icon, title, body, actions, hints, _ = world.server.sent[0]
    assert name == "Our Name" and icon == f"kite-droid-{APP}"
    assert title.startswith("<b>hi</b> gnp.exe") and len(title) == notifications.TITLE_AT_MOST
    assert body.startswith("a &lt;a href=x&gt;&amp;&lt;/a&gt;\n") and "<" not in body
    labels = actions[3::2]
    assert len(labels) == 3 and all(len(one) <= 40 and "\n" not in one for one in labels)
    assert hints["desktop-entry"].get_string() == f"kite-droid-{APP}"


def test_without_markup_on_the_desktop_the_words_are_as_they_are():
    world = World(capabilities=())
    world.notes.post(APP, "One", "1:", Note("t", "a < b", buttons=(Button("Say", reply=True),)))
    assert world.server.sent[0][4] == "a < b"
    assert "inline-reply" not in world.server.sent[0][5]


def test_a_key_names_the_apps_own_and_a_press_says_whose():
    world = World()
    world.notes.post(APP, "One", "1:", Note("first", "", buttons=(Button("b"),)))
    world.notes.post(OTHER, "Two", "1:", Note("second", ""))
    assert [words[1] for words in world.server.sent] == [0, 0]
    world.server.signal("ActionInvoked", (1, "b0"))
    world.server.signal("ActionInvoked", (1, "b7"))
    world.server.signal("ActionInvoked", (99, "default"))
    assert [(got[0], got[2]) for got in world.presses] == [(APP, "0")]
    world.notes.cancel(OTHER, "1:")
    world.notes.cancel(OTHER, "2:")
    assert world.server.closed == [2] and world.notes.apps[APP].records


def test_ten_a_second_and_the_latest_of_each_follows():
    world = World()
    for number in range(30):
        world.notes.post(APP, "One", "1:", Note(f"step {number}", ""))
    assert len(world.server.sent) == 10
    world.notes.post(OTHER, "Two", "1:", Note("of another app", ""))
    assert len(world.server.sent) == 11, "its own ten"
    world.now = 1.0
    world.timers[0][1]()
    assert world.server.sent[-1][3] == "step 29" and len(world.server.sent) == 12


def test_no_more_than_so_many_at_once():
    world = World()
    for number in range(100):
        world.now += 1
        world.notes.post(APP, "One", f"{number}:", Note("n", ""))
    assert len(world.server.sent) == notifications.OPEN_AT_MOST


def test_taken_back_while_it_is_on_its_way():
    world = World()
    world.server.holding = True
    world.notes.post(APP, "One", "1:", Note("t", ""))
    world.notes.cancel(APP, "1:")
    world.server.held.pop()()
    assert world.server.closed == [1] and not world.notes.any()


def test_a_summary_is_not_shown_beside_what_it_sums_up():
    world = World()
    world.notes.post(APP, "One", "s:", Note("summary", "", group="g", summary=True))
    world.notes.post(APP, "One", "1:", Note("one", "", group="g"))
    assert world.server.closed == [1]


def test_a_closed_one_is_forgotten_and_a_service_one_goes_alone():
    world = World()
    world.notes.post(APP, "One", "1:", Note("stays", ""))
    world.notes.post(APP, "One", "9:", Note("service", "", service=True))
    world.notes.cancel_all(APP, lambda note: note.service)
    assert world.server.closed == [2]
    world.server.signal("NotificationClosed", (1, 2))
    assert not world.notes.any()


def test_our_line_about_an_app_takes_no_key_of_its_own_and_is_shown_when_it_is_full():
    world = World()
    for number in range(notifications.OPEN_AT_MOST):
        world.now += 1
        world.notes.post(APP, "One", f"{number}:", Note("n", ""))
    world.now += 1
    world.notes.post(APP, "One", notifications.OURS, Note("ours", "", service=True, ours=True))
    assert world.server.sent[-1][3] == "ours" and not world.notes.has_service(APP)
    world.notes.cancel(APP, "ours")
    assert not world.server.closed


def test_when_the_desktops_service_ends_nothing_is_left_of_what_it_showed():
    world = World()
    world.notes.post(APP, "One", "1:", Note("t", ""))
    first = world.server
    world.server = Server()
    first.signal("Gone", (0,))
    assert first.ended and not world.notes.any() and world.changes == [True]
    # The new one numbers from the start, and replaces nothing.
    world.now = 2
    world.notes.post(APP, "One", "1:", Note("again", ""))
    assert world.server.sent[0][1] == 0
    world.server.signal("NotificationClosed", (1, 2))
    assert world.changes == [True, False] and not world.notes.any()


def test_without_a_session_bus_nothing_is_shown_and_nothing_breaks():
    world = World()
    world.notes.desktop = mock.Mock(side_effect=notifications.GLib.Error("no bus"))
    world.notes.post(APP, "One", "1:", Note("t", ""))
    assert not world.notes.any()
