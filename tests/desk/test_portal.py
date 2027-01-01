"""Where the desktop's portal is missing, hangs, ends or answers nonsense. A portal of our own on a bus of
its own, so that no window and no desktop is needed."""

import shutil
import subprocess
import time
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

import sys

from gi.repository import Gio, GLib

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "host"))
from kitedroid import portal
from kitedroid.backends.generic import Generic, paths_of
from kitedroid.door.files import Pick

pytestmark = [
    pytest.mark.skipif(not shutil.which("dbus-daemon"), reason="dbus-daemon: tools/kd test"),
    # PyGObject's own way of making the made-up portal; what replaces it is newer than the image's GLib.
    pytest.mark.filterwarnings("ignore:Gio.DBusConnection.register_object is deprecated"),
]

XML = """<node>
<interface name="org.freedesktop.portal.FileChooser">
  <method name="OpenFile">
    <arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="a{sv}" direction="in"/>
    <arg type="o" direction="out"/>
  </method>
  <property name="version" type="u" access="read"/>
</interface>
<interface name="org.freedesktop.portal.Request"><method name="Close"/></interface>
</node>"""
QUESTION = Pick("open", False, (), "", "/tmp")


def spin(until, seconds: float = 5):
    context = GLib.MainContext.default()
    end = time.monotonic() + seconds
    while not until():
        assert time.monotonic() < end, "nothing happened"
        context.iteration(False)
        time.sleep(0.002)


@pytest.fixture
def bus(tmp_path):
    command = ["dbus-daemon", "--session", f"--address=unix:path={tmp_path}/bus", "--nofork"]
    daemon = subprocess.Popen([*command, "--print-address=1"], stdout=subprocess.PIPE)
    address = daemon.stdout.readline().decode().strip()
    yield address
    daemon.kill()
    daemon.wait()


class Fake:
    """The portal's name and its file chooser. `answers` is what it does with a request."""

    def __init__(self, address: str, answers: str, version: int = 4):
        flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
        flags |= Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
        self.bus = Gio.DBusConnection.new_for_address_sync(address, flags, None, None)
        self.answers, self.version = answers, version
        self.asked: list[tuple] = []
        self.closed: list[str] = []
        self.held = []
        node = Gio.DBusNodeInfo.new_for_xml(XML)
        self.chooser, self.request = node.interfaces
        self.bus.register_object(portal.PATH, self.chooser, self._call, self._get, None)
        named = []
        Gio.bus_own_name_on_connection(
            self.bus, portal.NAME, Gio.BusNameOwnerFlags.NONE, lambda *_: named.append(1), None
        )
        spin(lambda: named)

    def _get(self, *_: object) -> GLib.Variant:
        return GLib.Variant("u", self.version)

    def _call(self, _bus, sender, _path, _interface, method, params, invocation) -> None:
        self.asked.append(params.unpack())
        if self.answers == "never replies":
            self.held.append(invocation)
            return
        token = params.unpack()[2]["handle_token"]
        handle = f"{portal.PATH}/request/{sender[1:].replace('.', '_')}/{token}"
        self.bus.register_object(handle, self.request, self._close, None, None)
        invocation.return_value(GLib.Variant("(o)", (handle,)))
        answer = None
        if self.answers == "nonsense":
            answer = GLib.Variant("(s)", ("yes",))
        elif self.answers.startswith("code "):
            answer = GLib.Variant("(ua{sv})", (int(self.answers[5:]), {}))
        elif self.answers == "chosen":
            uris = GLib.Variant("as", ["file:///tmp/a", "file:///tmp/b"])
            answer = GLib.Variant("(ua{sv})", (0, {"uris": uris}))
        if answer:
            self.bus.emit_signal(sender, handle, "org.freedesktop.portal.Request", "Response", answer)

    def _close(self, _bus, _sender, path, _interface, _method, _params, invocation) -> None:
        self.closed.append(path)
        invocation.return_value(None)


class Asking:
    def __init__(self, address: str, question: Pick = QUESTION):
        self.got: list[tuple] = []
        self.named: list[str] = []
        self.generic = Generic(portal.Portal("org.kitedroid.Test", address), "Test", self._parent)
        self.withdraw = self.generic.choose_files(question, lambda *answer: self.got.append(answer))

    def _parent(self, then) -> None:
        then("", lambda: self.named.append("given up"))

    def answer(self) -> tuple:
        spin(lambda: self.got)
        assert len(self.got) == 1
        return self.got[0]


def test_no_portal_at_all(bus):
    asking = Asking(bus)
    paths, why = asking.answer()
    assert paths is None and "xdg-desktop-portal" in why
    assert asking.named == ["given up"]


def test_no_session_bus(tmp_path):
    paths, why = Asking(f"unix:path={tmp_path}/nothing").answer()
    assert paths is None and "session bus" in why


def test_a_portal_that_chooses(bus):
    fake = Fake(bus, "chosen")
    assert Asking(bus).answer() == ([("/tmp/a", True)],)
    parent, title, options = fake.asked[0]
    assert parent == "" and title == "Android app “Test”: open a file" and options["modal"]


@pytest.mark.parametrize(
    ("answers", "expected"), [("code 1", ([],)), ("code 2", None), ("code 7", None), ("nonsense", None)]
)
def test_what_else_it_may_answer(bus, answers, expected):
    Fake(bus, answers)
    got = Asking(bus).answer()
    if expected:
        assert got == expected
    else:
        assert got[0] is None and got[1]


def test_a_portal_too_old_for_folders(bus):
    Fake(bus, "chosen", version=2)
    paths, why = Asking(bus, Pick("folder", False, (), "", "/tmp")).answer()
    assert paths is None and "folders" in why


def test_a_portal_that_never_takes_the_request(bus, monkeypatch):
    monkeypatch.setattr(portal, "CALL_SECONDS", 1)
    Fake(bus, "never replies")
    paths, why = Asking(bus).answer()
    assert paths is None and why


def test_a_portal_that_never_answers_is_told_when_the_question_goes(bus):
    fake = Fake(bus, "silent")
    asking = Asking(bus)
    spin(lambda: fake.asked)
    # Nothing is held up meanwhile, and no answer is made up.
    turns = []
    GLib.timeout_add(300, lambda: turns.append(1))
    spin(lambda: turns)
    assert not asking.got
    asking.withdraw()
    spin(lambda: fake.closed)
    assert not asking.got and asking.named == ["given up"]


def test_withdrawn_before_the_portal_has_taken_it(bus):
    fake = Fake(bus, "silent")
    asking = Asking(bus)
    spin(lambda: fake.asked)
    asking.withdraw()
    spin(lambda: fake.closed)
    assert not asking.got


def test_a_portal_that_ends(bus):
    fake = Fake(bus, "silent")
    asking = Asking(bus)
    spin(lambda: fake.asked)
    fake.bus.close_sync(None)
    paths, why = asking.answer()
    assert paths is None and "ended" in why


@pytest.mark.parametrize(
    "results",
    [
        {},
        {"uris": "file:///tmp/a"},
        {"uris": [1, None]},
        {"uris": ["http://example.org/a", "file://elsewhere.example/a", "trash:///a", "/tmp/a"]},
    ],
)
def test_what_is_not_a_file_here_is_left_out(results):
    assert paths_of(results, many=True) == []


def test_only_as_many_as_were_asked_for_are_taken():
    results = {"uris": ["file:///a%20b", "file:///c"], "writable": False}
    assert paths_of(results, many=False) == [("/a b", False)]
    assert len(paths_of(results, many=True)) == 2
