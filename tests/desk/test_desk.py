"""The hidden desktop itself: a person can use a window on it, and nothing of it is left when it ends."""

import itertools
import os
import shutil
import unittest
from pathlib import Path
from unittest import mock

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

import desk as desk_module
from desk import RENDER_NODE, Desk, in_container
from person import Person, Picture
from programs import DeskError, processes

pytestmark = pytest.mark.skipif(
    not (in_container() and shutil.which("sway")),
    reason="the desktop is in its own container: tools/kd test",
)

WINDOW = ["python3", str(Path(__file__).with_name("window.py"))]


def use_the_window(case: unittest.TestCase, desk: Desk) -> None:
    """Opens the window, types into it and reads back what it shows."""
    you = Person(desk)
    desk.start(WINDOW, name="window")
    you.find_text("Allow")
    you.type("Hello kite 17")
    you.find_text("You wrote Hello kite 17")
    case.assertEqual(desk.windows(), ["Desk check"])


def holders(node: Path, processes_to_ask: list[int]) -> list[int]:
    """Which of these processes have the node open."""
    found = []
    for pid in processes_to_ask:
        files = Path(f"/proc/{pid}/fd")
        if any(os.path.realpath(file) == str(node) for file in files.iterdir()):
            found.append(pid)
    return found


class PersonTest(unittest.TestCase):
    def test_a_person_uses_a_window(self):
        with Desk() as desk:
            use_the_window(self, desk)
            you = Person(desk)
            you.key("BackSpace")
            you.find_text("You wrote Hello kite 1")
            x, y = you.find_text("Allow")
            you.press(x, y)
            you.find_text("The button was pressed")
            x, y = you.find_text("Pull me")
            you.drag(x, y, x + 300, y)
            you.find_text("Pulled 3 hundred to the right")
            picture = you.picture()
            self.assertEqual((picture.width, picture.height), (desk.width, desk.height))

    def test_the_parts_of_the_desktop_are_there(self):
        with Desk() as desk:
            sinks = desk.run(["wpctl", "status", "--name"]).decode()
            self.assertIn("silent-speaker", sinks)
            ask = [
                "dbus-send",
                "--session",
                "--print-reply",
                "--dest=org.freedesktop.portal.Desktop",
                "/org/freedesktop/portal/desktop",
                "org.freedesktop.DBus.Properties.Get",
            ]
            for portal in ("FileChooser", "ScreenCast", "Screenshot"):
                with self.subTest(portal):
                    said = desk.run([*ask, f"string:org.freedesktop.portal.{portal}", "string:version"])
                    self.assertIn(b"uint32", said)

    def test_the_graphics_chip_is_not_there_unless_a_test_asks(self):
        """`kd test` gives the device only to the run of the tests marked `needs_gpu`."""
        self.assertFalse(RENDER_NODE.exists())

    def test_a_screen_that_keeps_changing_is_not_still(self):
        pictures = (Picture(1, 1, bytes([number % 256])) for number in itertools.count())
        you = Person(Desk())
        with (
            mock.patch.object(you, "picture", lambda: next(pictures)),
            self.assertRaisesRegex(TimeoutError, "still changing"),
        ):
            you.wait_still(timeout=0.5)

    @pytest.mark.needs_gpu
    def test_with_the_graphics_chip(self):
        with Desk(gpu=True) as desk:
            use_the_window(self, desk)
            screen, window = desk.pid_of("sway"), desk.pid_of("window")
            self.assertEqual(holders(RENDER_NODE, [screen, window]), [screen, window])


class NothingLeftTest(unittest.TestCase):
    """Every process of the container is counted, also ended ones that nobody has collected."""

    def setUp(self):
        self.before = set(processes())

    def assert_nothing_left(self, folder: Path) -> None:
        left = {pid: Path(f"/proc/{pid}/stat").read_text() for pid in set(processes()) - self.before}
        self.assertEqual(left, {})
        self.assertFalse(folder.exists())

    def test_after_a_clean_end(self):
        with Desk() as desk:
            folder = desk.folder
            use_the_window(self, desk)
        self.assert_nothing_left(folder)

    def test_after_an_error_in_the_middle(self):
        with self.assertRaisesRegex(RuntimeError, "in the middle"), Desk() as desk:
            folder = desk.folder
            use_the_window(self, desk)
            # One that will not end when asked, and one that leaves a child behind in a session of its own.
            desk.start(["sh", "-c", "trap '' TERM; sleep 600"], name="stubborn")
            desk.run(["sh", "-c", "setsid sleep 600 >/dev/null 2>&1 &"])
            raise RuntimeError("in the middle")
        self.assert_nothing_left(folder)

    def test_after_a_start_that_fails(self):
        folders = []

        def fail(desk):
            folders.append(desk.folder)
            raise DeskError("the portals would not start")

        with (
            mock.patch.object(Desk, "_start_portals", fail),
            self.assertRaisesRegex(DeskError, "would not start"),
        ):
            Desk().__enter__()
        self.assert_nothing_left(folders[0])

    def test_a_program_that_does_not_start_says_why(self):
        with (
            mock.patch.object(desk_module, "SWAY_CONFIG", "include /nowhere\nexec false\n"),
            mock.patch.object(desk_module, "PATIENCE", 1),
            self.assertRaisesRegex(DeskError, "sway did not start"),
        ):
            Desk().__enter__()
        self.assertEqual(set(processes()) - self.before, set())

    def test_not_outside_a_container(self):
        with (
            mock.patch.object(desk_module, "in_container", lambda: False),
            self.assertRaisesRegex(DeskError, "in its container only"),
        ):
            Desk().__enter__()
        self.assertEqual(set(processes()) - self.before, set())
