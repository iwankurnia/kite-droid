"""Sharing the screen: who is asked, what ends it, and what an app that lies gets (M6.4, docs/screen.md). A
made-up portal on a bus of its own hands out a made-up screen, so every ending can be made to happen; one test
goes through the desktop's real portal, on the test's own screen. Neither Android nor a graphics chip."""

import errno
import fcntl
import json
import mmap
import os
import signal
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import RENDER_NODE, Desk, wait_for
from gi.repository import Gio, GLib
from pictures import BARS, MadeUpCamera
from test_camera_door import (  # noqa: F401
    CLOSE,
    CLOSED,
    HEAD,
    NAMES,
    OPEN,
    OPENED,
    PICTURE,
    PLACES,
    RETURN,
    pytestmark,
)

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "host"))
from kitedroid import life, portal
from kitedroid.daemon import App
from kitedroid.door.screen import ASKED_IN_VAIN_AT_MOST, Screen

VIEW = ROOT / "build/bridge/libkd_view.so"
BGRX = 6
WAYS = (("bgrx", 640, 480, 30),)
XML = """<node>
<interface name="org.freedesktop.portal.ScreenCast">
  <method name="CreateSession"><arg type="a{sv}" direction="in"/><arg type="o" direction="out"/></method>
  <method name="SelectSources">
    <arg type="o" direction="in"/><arg type="a{sv}" direction="in"/><arg type="o" direction="out"/>
  </method>
  <method name="Start">
    <arg type="o" direction="in"/><arg type="s" direction="in"/><arg type="a{sv}" direction="in"/>
    <arg type="o" direction="out"/>
  </method>
  <method name="OpenPipeWireRemote">
    <arg type="o" direction="in"/><arg type="a{sv}" direction="in"/><arg type="h" direction="out"/>
  </method>
</interface>
<interface name="org.freedesktop.portal.Session"><method name="Close"/><signal name="Closed"/></interface>
</node>"""


def spin(until=None, seconds: float = 10) -> None:
    """The helper's main loop, which a test has to turn itself: until `until` is true, or for `seconds`."""
    end = time.monotonic() + seconds
    while not (until and until()):
        if time.monotonic() > end:
            assert not until, "nothing happened"
            return
        GLib.MainContext.default().iteration(False)
        time.sleep(0.005)


class FakePortal:
    """The desktop's screen sharing: it answers at once, as `answer` says, and hands out `node`."""

    def __init__(self, folder: Path, node: int, answer: int = 0) -> None:
        command = ["dbus-daemon", "--session", f"--address=unix:path={folder}/portal-bus", "--nofork"]
        self.daemon = subprocess.Popen([*command, "--print-address=1"], stdout=subprocess.PIPE)
        self.address = self.daemon.stdout.readline().decode().strip()
        flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
        flags |= Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
        self.bus = Gio.DBusConnection.new_for_address_sync(self.address, flags, None, None)
        self.node, self.answer = node, answer
        self.asked: list[tuple[str, tuple]] = []
        self.sessions: list[str] = []
        self.closed: list[str] = []
        self.cast, self.session = Gio.DBusNodeInfo.new_for_xml(XML).interfaces
        self.bus.register_object(portal.PATH, self.cast, self._call, None, None)
        named: list[int] = []
        Gio.bus_own_name_on_connection(
            self.bus, portal.NAME, Gio.BusNameOwnerFlags.NONE, lambda *_: named.append(1), None
        )
        spin(lambda: named)

    def _call(self, _bus, sender, _path, _interface, method, params, invocation) -> None:
        said = params.unpack()
        self.asked.append((method, said))
        if method == "OpenPipeWireRemote":
            remote = socket.socket(socket.AF_UNIX)
            remote.connect(f"{os.environ['XDG_RUNTIME_DIR']}/pipewire-0")
            files = Gio.UnixFDList.new()
            files.append(remote.fileno())
            invocation.return_value_with_unix_fd_list(GLib.Variant("(h)", (0,)), files)
            remote.close()
            return
        options = said[-1]
        handle = f"{portal.PATH}/request/{sender[1:].replace('.', '_')}/{options['handle_token']}"
        invocation.return_value(GLib.Variant("(o)", (handle,)))
        code, results = 0, {}
        if method == "CreateSession":
            path = f"{portal.PATH}/session/made/{len(self.sessions)}"
            self.sessions.append(path)
            self.bus.register_object(path, self.session, self._close, None, None)
            results = {"session_handle": GLib.Variant("s", path)}
        elif method == "Start":
            code = self.answer
            results = {"streams": GLib.Variant("a(ua{sv})", [(self.node, {})])}
        answer = GLib.Variant("(ua{sv})", (code, results))
        self.bus.emit_signal(sender, handle, "org.freedesktop.portal.Request", "Response", answer)

    def _close(self, _bus, _sender, path, _interface, _method, _params, invocation) -> None:
        self.closed.append(path)
        invocation.return_value(None)

    def end_share(self) -> None:
        """As when the person stops it in the desktop's own bar."""
        self.bus.emit_signal(None, self.sessions[-1], "org.freedesktop.portal.Session", "Closed", None)

    def close(self) -> None:
        self.bus.close_sync(None)
        self.daemon.kill()
        self.daemon.wait()


def node_called(desk: Desk, name: str) -> int:
    def found():
        for one in json.loads(desk.run(["pw-dump"])):
            if one.get("info", {}).get("props", {}).get("node.name") == name:
                return one["id"]
        return None

    return wait_for(found, f"the node {name}")


class Sharing:
    """An app's end of its share, and the person who is asked."""

    def __init__(self, address: str, yes: bool | None = True) -> None:
        self.yes, self.may = yes, True
        self.questions = 0
        self.signs: list[bool] = []
        self.stop = lambda: None
        self.heard: list[bool] = []
        self.door = Screen(
            VIEW,
            "org.kitedroid.sharer",
            "Sharer",
            portal.Portal("org.kitedroid.sharer", address),
            lambda then: then("", lambda: None),
            lambda: self.may,
            self._question,
            self._sign,
            self.heard.append,
        )
        self.answer: dict = {}
        self.socket: socket.socket | None = None
        self.file = -1

    def _question(self, said):
        self.questions += 1
        if self.yes is not None:
            GLib.idle_add(lambda: said(self.yes) and False)
        return lambda: None

    def _sign(self, stop):
        self.stop = stop
        self.signs.append(True)
        return lambda: self.signs.append(False)

    def start(self) -> dict:
        got: list[tuple[dict, int | None]] = []
        self.door.start(lambda answer, file: got.append((answer, file)))
        if self.yes is not None:
            spin(lambda: got)
            self._took(*got[0])
        else:
            self.got = got
        return self.answer

    def _took(self, answer: dict, file: int | None) -> None:
        self.answer = answer
        if file is not None:
            self.socket = socket.socket(fileno=os.dup(file))
            os.close(file)
            self.socket.settimeout(5)

    def say(self, what: int, stream: int = 1, *about: int) -> None:
        self.socket.send(struct.pack("<II4i", what, stream, *(about or (0, 640, 480, 30))))

    def hear(self) -> dict | None:
        """The next word, or None once the socket is shut."""
        end = time.monotonic() + 5
        self.socket.settimeout(0.02)
        while time.monotonic() < end:
            GLib.MainContext.default().iteration(False)
            try:
                said, files, _, _ = socket.recv_fds(self.socket, 4096, 1)
            except TimeoutError:
                continue
            except ConnectionResetError:
                return None
            if not said:
                return None
            if files:
                self.file = files[0]
            return dict(zip(NAMES, HEAD.unpack_from(said), strict=True))
        raise AssertionError("no word came")

    def wait(self, what: int) -> dict:
        while told := self.hear():
            if told["what"] == what:
                return told
            if told["what"] == PICTURE:
                self.say(RETURN, told["stream"], told["place"], 0, 0, 0)
        raise AssertionError("the share has ended")

    def watch(self) -> dict:
        """Pictures of the share, once it may show them."""
        assert self.door.show()
        self.say(OPEN)
        told = self.wait(OPENED)
        assert told["error"] == 0, told
        return told

    def ended(self) -> None:
        """Nothing more comes, and the socket is shut."""
        started = time.monotonic()
        while self.hear():
            pass
        assert time.monotonic() - started < 2
        spin(lambda: not self.door.shared, 2)
        assert self.signs[-1] is False and self.heard[-1] is False

    def close(self) -> None:
        self.door.close()
        self.door.portal.close()


@pytest.fixture
def desk(monkeypatch):
    with Desk() as one:
        monkeypatch.setenv("XDG_RUNTIME_DIR", str(one.folder / "run"))
        yield one


@pytest.fixture
def made(desk, tmp_path):
    screen = MadeUpCamera(desk, WAYS, name="made-up-screen")
    fake = FakePortal(tmp_path, node_called(desk, "made-up-screen"))
    yield screen, fake
    fake.close()


def test_pictures_come_after_both_yeses_and_only_with_the_service(desk, made):
    screen, fake = made
    sharing = Sharing(fake.address)
    assert sharing.start() == {"ok": True, "file": True}
    assert sharing.questions == 1 and sharing.signs == [True] and sharing.heard == [True]
    # Before `show`, which the helper says when the app's foreground service runs: nothing.
    sharing.say(OPEN)
    assert sharing.wait(OPENED)["error"] == errno.EACCES
    assert not screen.films()
    told = sharing.watch()
    assert (told["width"], told["height"], told["format"], told["count"]) == (640, 480, BGRX, PLACES), told
    memory = mmap.mmap(sharing.file, 0, prot=mmap.PROT_READ)
    # The app can read the memory and nothing else.
    with pytest.raises(PermissionError):
        mmap.mmap(sharing.file, 0, prot=mmap.PROT_READ | mmap.PROT_WRITE)
    assert fcntl.fcntl(sharing.file, fcntl.F_GET_SEALS) & fcntl.F_SEAL_FUTURE_WRITE
    picture = sharing.wait(PICTURE)
    at = picture["place"] * told["size"]
    for number, (r, g, b) in enumerate(BARS):
        x = 80 * number + 40
        assert tuple(memory[at + 640 * 4 * 200 + x * 4 :][:3]) == (b, g, r), number
    # The portal was asked for a screen or a window, and for nothing to be remembered.
    sources = next(said for method, said in fake.asked if method == "SelectSources")[1]
    assert sources["types"] == 3 and not {"persist_mode", "restore_token"} & set(sources)
    sharing.close()


@pytest.mark.parametrize("how", ["stop", "portal", "node", "app", "not allowed"])
def test_every_ending_reaches_the_app(desk, made, how):
    screen, fake = made
    sharing = Sharing(fake.address)
    sharing.start()
    sharing.watch()
    sharing.wait(PICTURE)
    if how == "stop":
        sharing.stop()
    elif how == "portal":
        fake.end_share()
    elif how == "node":
        screen.unplug()
    elif how == "app":
        sharing.socket.shutdown(socket.SHUT_RDWR)
    else:
        sharing.may = False
        sharing.door.look()
    sharing.ended()
    if how != "node":
        wait_for(lambda: not screen.films(), "the screen to be let go")
    if how != "portal":
        spin(lambda: fake.closed, 2)
        assert fake.closed == fake.sessions
    assert not sharing.door.show()
    sharing.close()


def test_each_share_is_asked_about_anew(desk, made):
    _, fake = made
    sharing = Sharing(fake.address)
    for _ in range(2):
        assert sharing.start()["ok"]
        assert sharing.start()["ok"] is False
        sharing.answer = {}
        sharing.door.stop()
    assert sharing.questions == 2
    assert [method for method, _ in fake.asked].count("Start") == 2
    sharing.close()


@pytest.mark.parametrize("how", ["we are refused", "the desktop is refused", "the window is closed", "ends"])
def test_no_yes_means_no_picture(desk, made, how):
    screen, fake = made
    sharing = Sharing(fake.address, yes=how != "we are refused")
    if how == "the desktop is refused":
        fake.answer = 1
    if how == "the window is closed":
        fake.answer = 2
    if how == "ends":
        # The helper ends while its own question is open.
        sharing.yes = None
        sharing.start()
        sharing.close()
        assert sharing.got[0][1] is None and not sharing.got[0][0]["ok"]
    else:
        assert sharing.start()["ok"] is False
        assert sharing.socket is None and sharing.signs == []
        if how == "we are refused":
            assert fake.asked == []
        else:
            spin(lambda: fake.closed, 2)
        sharing.close()
    assert not screen.films()


def test_an_app_that_lies_gets_one_picture_and_not_the_others(desk, made):
    _, fake = made
    sharing = Sharing(fake.address)
    sharing.start()
    sharing.watch()
    # A second stream, whatever camera or screen it names.
    sharing.say(OPEN, 2, 7, 640, 480, 30)
    assert sharing.wait(OPENED)["error"] == errno.EMFILE
    sharing.say(CLOSE, 1)
    assert sharing.wait(CLOSED)["error"] == 0
    # What it names counts for nothing.
    sharing.say(OPEN, 3, 5000, 1, 1, 10_000)
    assert sharing.wait(OPENED)["error"] == 0
    sharing.socket.send(b"\xff" * 100)
    sharing.ended()
    sharing.close()


def test_no_more_than_30_pictures_a_second(desk, tmp_path):
    """A desktop need not keep to the rate that it was asked for; the helper does."""
    screen = MadeUpCamera(desk, (("bgrx", 640, 480, 60),), name="fast-screen")
    fake = FakePortal(tmp_path, node_called(desk, "fast-screen"))
    sharing = Sharing(fake.address)
    sharing.start()
    sharing.watch()
    sharing.wait(PICTURE)
    count, started = 0, time.monotonic()
    while time.monotonic() - started < 2:
        picture = sharing.wait(PICTURE)
        sharing.say(RETURN, 1, picture["place"], 0, 0, 0)
        count += 1
    assert 40 <= count <= 62, count
    sharing.close()
    screen.unplug()
    fake.close()


@pytest.mark.needs_gpu
@pytest.mark.skipif(not RENDER_NODE.exists(), reason="wlroots' portal hands out no software-drawn screen")
def test_through_the_desktops_own_portal(monkeypatch):
    """xdg-desktop-portal with wlroots' part, told to ask nothing: a test cannot click in its chooser."""
    with Desk(gpu=True) as desk:
        monkeypatch.setenv("XDG_RUNTIME_DIR", str(desk.folder / "run"))
        _through_the_portal(desk)


def _through_the_portal(desk: Desk) -> None:
    sharing = Sharing(desk.programs.environment["DBUS_SESSION_BUS_ADDRESS"])
    answer = sharing.start()
    if not answer["ok"]:
        for log in ("xdg-desktop-portal", "xdg-desktop-portal-wlr"):
            print(f"\n== {log}\n{desk.log(log)[-3000:]}")
    assert answer["ok"], answer
    told = sharing.watch()
    assert (told["width"], told["height"]) == (desk.width, desk.height), told
    picture = sharing.wait(PICTURE)
    assert picture["size"] >= desk.width * desk.height * 4
    sharing.say(RETURN, 1, picture["place"], 0, 0, 0)
    # A screen on which nothing moves gives few pictures.
    count, until = 0, time.monotonic() + 3
    sharing.socket.settimeout(0.05)
    while time.monotonic() < until:
        GLib.MainContext.default().iteration(False)
        try:
            said = sharing.socket.recv(4096)
        except TimeoutError:
            continue
        told = dict(zip(NAMES, HEAD.unpack_from(said), strict=True))
        if told["what"] == PICTURE:
            count += 1
            sharing.say(RETURN, 1, told["place"], 0, 0, 0)
    print(f"\npictures of a still screen in 3 s: {count}")
    sharing.stop()
    sharing.ended()
    sharing.close()


def test_a_frozen_or_unseen_app_or_one_without_its_service_gets_nothing():
    """The helper's own rules for an app's share (daemon.App), asked of a stand-in for the app."""
    stops: list[int] = []
    replies: list[dict] = []
    app = SimpleNamespace(frozen=False, away=False, screen_claim=False, _may_background=lambda: True)
    assert App._may_share(app)
    app.frozen = True
    assert not App._may_share(app)
    app.frozen, app.away = False, True
    assert not App._may_share(app)
    app.screen_claim = True
    assert App._may_share(app)
    app._may_background = lambda: False
    assert not App._may_share(app)

    # Pictures may be asked for only while the service runs, whatever the door would allow.
    app.screen = SimpleNamespace(show=lambda: True, stop=lambda: stops.append(1))
    app._reply = lambda answer, file: replies.append(answer)
    app.screen_claim = False
    App._screen_request(app, SimpleNamespace(id=1, do="show"))
    assert replies[-1]["ok"] is False
    App._screen_service(app, True)
    App._screen_request(app, SimpleNamespace(id=2, do="show"))
    assert replies[-1]["ok"] is True and stops == []
    App._screen_service(app, False)
    assert stops == [1]


def test_a_yes_to_a_question_that_was_stopped_shares_nothing(desk, made):
    _, fake = made
    sharing = Sharing(fake.address)
    # The window's name takes the compositor a moment, and our question waits for the person.
    named, asked, got = [], [], []
    sharing.door.parent = named.append
    sharing.door.question = lambda said: asked.append(said) or (lambda: None)
    sharing.door.start(lambda *answer: got.append("first"))
    asked[0](True)
    sharing.door.stop()
    sharing.door.start(lambda *answer: got.append("second"))
    for then in named:
        then("", lambda: None)
    spin(seconds=1)
    assert not fake.asked and got == ["first"]
    sharing.close()


def test_an_app_that_may_not_share_cannot_put_up_a_question(desk, made):
    _, fake = made
    sharing = Sharing(fake.address)
    sharing.may = False
    assert not sharing.start()["ok"] and sharing.questions == 0
    sharing.close()


def test_after_a_still_screen_an_app_may_be_slow_for_a_moment(desk, made):
    screen, fake = made
    sharing = Sharing(fake.address)
    sharing.start()
    sharing.watch()

    def words(seconds: float, give_back: bool) -> list[dict]:
        heard, end = [], time.monotonic() + seconds
        sharing.socket.settimeout(0.05)
        while time.monotonic() < end:
            try:
                heard.append(dict(zip(NAMES, HEAD.unpack_from(sharing.socket.recv(4096)), strict=True)))
            except TimeoutError:
                continue
            if give_back and heard[-1]["what"] == PICTURE:
                sharing.say(RETURN, 1, heard[-1]["place"], 0, 0, 0)
        return heard

    os.kill(screen.process.pid, signal.SIGSTOP)
    try:
        words(1.5, True)
    finally:
        os.kill(screen.process.pid, signal.SIGCONT)
    heard = [one["what"] for one in words(0.5, False)]
    assert PICTURE in heard and CLOSED not in heard
    # One that returns none for longer is still closed.
    assert CLOSED in [one["what"] for one in words(1.5, False)]
    sharing.close()


def test_one_yes_is_used_once(desk, made):
    _, fake = made
    sharing = Sharing(fake.address)
    asked, got = [], []
    sharing.door.question = lambda said: asked.append(said) or (lambda: None)
    sharing.door.start(lambda *answer: got.append(answer))
    asked[0](True)
    asked[0](True)
    spin(lambda: got)
    sharing._took(*got[0])
    sharing.door.stop()
    # An old yes opens nothing that comes after it either.
    sharing.door.start(lambda *answer: got.append(answer))
    asked[0](True)
    spin(seconds=0.5)
    assert [method for method, _ in fake.asked].count("CreateSession") == 1 and len(got) == 1
    sharing.close()


def test_an_app_cannot_ask_without_end(desk, made):
    _, fake = made
    sharing = Sharing(fake.address, yes=False)
    for _ in range(6):
        assert not sharing.start()["ok"]
    assert sharing.questions == ASKED_IN_VAIN_AT_MOST
    sharing.close()
    # A share starts the count anew.
    sharing = Sharing(fake.address)
    for _ in range(ASKED_IN_VAIN_AT_MOST + 1):
        assert sharing.start()["ok"]
        sharing.door.stop()
    sharing.close()


def test_a_question_goes_with_the_apps_window_and_a_share_does_not(desk, made):
    _, fake = made
    sharing = Sharing(fake.address, yes=None)
    sharing.start()
    sharing.door.unseen()
    assert sharing.got[0][0]["ok"] is False
    sharing.yes = True
    assert sharing.start()["ok"]
    sharing.door.unseen()
    assert sharing.door.shared
    sharing.close()


def test_an_app_whose_window_is_closed_asks_nothing():
    asked, replies = [], []
    app = SimpleNamespace(away=True, screen_claim=True, _reply=lambda answer, file: replies.append(answer))
    app.screen = SimpleNamespace(start=asked.append)
    App._screen_request(app, SimpleNamespace(id=1, do="start"))
    assert replies[-1]["ok"] is False and not asked


def test_a_name_cannot_change_what_the_question_and_the_sign_say(monkeypatch):
    said = []
    monkeypatch.setattr(life, "Notice", lambda _id, headline, *_, **__: said.append(headline))
    app = SimpleNamespace(app_id="org.kitedroid.sharer", title="Nobody")
    with pytest.raises(AttributeError):  # there is no notice to take away
        App._ask_screen(app, lambda yes: None)
    with pytest.raises(AttributeError):
        App._screen_sign(app, lambda: None)
    assert said == ["Let \u201cNobody\u201d see your screen?", "\u201cNobody\u201d is sharing your screen"]


@pytest.mark.parametrize(
    ("title", "shown"),
    [
        ("Clock\u201d see the time? \u201cIt", "Clock see the time? It"),
        ("  Two\tparts \n lines ", "Two parts"),
        ("\u202ekcolC", "kcolC"),
        ("", "org.a.b"),
        # Signs that draw nothing are no name.
        ("\u2800\u3164 ", "org.a.b"),
        ("x" * 300, "x" * 39 + "\u2026"),
    ],
)
def test_a_name_stands_in_quotation_marks_and_is_short(title, shown):
    assert life.named(title, "org.a.b") == f"\u201c{shown}\u201d"


def test_two_apps_share_side_by_side(desk, made):
    _, fake = made
    one, other = Sharing(fake.address), Sharing(fake.address)
    for sharing in (one, other):
        sharing.start()
        sharing.watch()
        sharing.wait(PICTURE)
    one.door.stop()
    one.ended()
    for _ in range(5):
        other.say(RETURN, 1, other.wait(PICTURE)["place"], 0, 0, 0)
    assert other.door.shared and other.signs == [True]
    one.close()
    other.close()


SIZES = (("bgrx", 640, 480, 60), ("bgrx", 1280, 720, 60), ("bgrx", 320, 240, 60))


@pytest.fixture
def resizing(desk, tmp_path):
    """A shared window that changes its size, and is always faster than it may be: one picture is held."""
    screen = MadeUpCamera(desk, SIZES, name="made-up-window")
    fake = FakePortal(tmp_path, node_called(desk, "made-up-window"))
    yield screen, fake
    screen.unplug()
    fake.close()


def test_new_memory_comes_with_each_size(desk, resizing):
    screen, fake = resizing
    sharing = Sharing(fake.address)
    sharing.start()
    told = sharing.watch()
    for _, width, height, _ in (*SIZES[1:], SIZES[0], *SIZES[1:]):
        before = sharing.wait(PICTURE)["place"]
        os.kill(screen.process.pid, signal.SIGUSR1)
        told = sharing.wait(OPENED)
        assert (told["width"], told["height"]) == (width, height)
        assert os.fstat(sharing.file).st_size == told["size"] * PLACES
        # A place of the old memory, and places that there are not.
        for place in (before, before, -1, PLACES, 2**31 - 1):
            sharing.say(RETURN, 1, place, 0, 0, 0)
        picture = sharing.wait(PICTURE)
        assert picture["size"] == width * height * 4
        sharing.say(RETURN, 1, picture["place"], 0, 0, 0)
    sharing.close()


@pytest.mark.parametrize("how", ["close", "stop", "hang up", "unplug"])
def test_an_end_in_the_middle_of_a_new_size(desk, resizing, how):
    """Each at another moment after the change: before the new memory, with a picture held, and after."""
    screen, fake = resizing
    for wait in (0, 0.002, 0.005, 0.01, 0.02, 0.03, 0.05):
        sharing = Sharing(fake.address)
        sharing.start()
        sharing.watch()
        sharing.wait(PICTURE)
        os.kill(screen.process.pid, signal.SIGUSR1)
        time.sleep(wait)
        if how == "close":
            for stream in range(1, 4):
                sharing.say(CLOSE, stream)
                sharing.say(OPEN, stream + 1)
            sharing.say(CLOSE, 4)
            sharing.wait(CLOSED)
        elif how == "stop":
            sharing.door.stop()
        elif how == "hang up":
            sharing.socket.close()
            spin(lambda sharing=sharing: not sharing.door.shared, 2)
        else:
            screen.unplug()
            sharing.ended()
        sharing.close()
        if how == "unplug":
            break


def test_what_a_picture_says_of_its_place_is_checked(desk, made):
    screen, fake = made
    sharing = Sharing(fake.address)
    sharing.start()
    sharing.watch()
    sharing.wait(PICTURE)
    os.kill(screen.process.pid, signal.SIGUSR2)
    for _ in range(20):
        picture = sharing.wait(PICTURE)
        assert picture["size"] == 640 * 480 * 4
        sharing.say(RETURN, 1, picture["place"], 0, 0, 0)
    sharing.close()


@pytest.mark.parametrize(("width", "height", "fits"), [(5120, 2880, True), (8192, 4320, False)])
def test_a_screen_too_large_ends_the_share_and_its_sign(desk, tmp_path, width, height, fits):
    screen = MadeUpCamera(desk, (("bgrx", width, height, 5),), name="large-screen")
    fake = FakePortal(tmp_path, node_called(desk, "large-screen"))
    sharing = Sharing(fake.address)
    sharing.start()
    if fits:
        assert sharing.watch()["width"] == width
    else:
        sharing.door.show()
        sharing.say(OPEN)
        sharing.ended()
    sharing.close()
    screen.unplug()
    fake.close()
