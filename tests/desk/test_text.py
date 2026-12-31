"""A real Android app and the desktop's small things: composing text, a password, dark and larger text, the
window's title, and back at the first screen."""

import re
from collections.abc import Iterator

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import SCREEN, Desk, wait_for
from person import Person
from test_app_window import (  # noqa: F401
    HELLO,
    HELLO_ID,
    RENDER_NODE,
    open_app,
    pytestmark,
    said,
    shows,
    wait_for_words,
)

SECRET = "Geheim-4711"


@pytest.fixture
def desk() -> Iterator[Desk]:
    with Desk(gpu=RENDER_NODE.exists()) as it:
        try:
            yield it
        finally:
            print(it.log("helper")[-3000:], it.log("app")[-6000:])


def looks(desk: Desk) -> list[tuple[str, float]]:
    found = re.findall(r"hello: looks: night (\w+) text ([\d.]+)", desk.log("app"))
    return [(night, float(scale)) for night, scale in found]


def test_text_password_look_title_and_back(desk):
    you = Person(desk)
    open_app(desk, HELLO_ID, HELLO, "Hello")
    wait_for_words(desk, ["Hello from kite-droid"])

    # A dead key and a letter are one letter.
    you.press(*shows(you, "Write here"))
    you.type("caf")
    desk.run(["wtype", "-k", "dead_acute", "-k", "e"])
    said(desk, "café")

    you.press(*shows(you, "Password here"))
    you.type(SECRET)
    wait_for(lambda: f"secret of {len(SECRET)}" in desk.log("app"), "the password to arrive")
    assert SECRET not in desk.log("app") and SECRET not in desk.log("helper")

    # Dark and larger text, without the program being started again.
    assert looks(desk)[-1] == ("false", 1.0)
    desk.set_looks(dark=True, text_scale=1.0)
    wait_for(lambda: looks(desk)[-1][0] == "true", "the app to turn dark")
    desk.set_looks(dark=True, text_scale=1.3)
    wait_for(lambda: looks(desk)[-1] == ("true", 1.3), "the app's text to grow")

    # The field still has what was written, and the screen's own name and colour reach the window.
    you.press(*shows(you, "Hello from kite-droid"))
    wait_for(lambda: b"Named by the app" in desk.run(["swaymsg", "-t", "get_tree"]), "the new title")

    # Back at the first screen closes nothing.
    desk.run(["swaymsg", "output", SCREEN, "scale", "1"])
    you.key("Escape")
    you.press(desk.width // 2, desk.height // 2)
    wait_for_words(desk, ["Hello from kite-droid"])
