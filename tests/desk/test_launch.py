"""An installed app as a person has it: in the menu with its icon, started through its entry, on the hidden
desktop. Everything is in folders of the test's own: nothing of anybody's menu or data is touched."""

import json
import os
import shlex
import shutil
import subprocess
import sys
from functools import partial
from pathlib import Path
from unittest import mock

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import RENDER_NODE, Desk, in_container, wait_for
from person import Person

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "host"), str(ROOT / "tools")]

import boxed
from kitedroid import daemon, desktop_entry, install, layers, library, toolbox

HELLO = ROOT / "build/tests/hello.apk"
APP = "org.kitedroid.hello"
CACHE = ROOT / "cache/apps"
# A whole Android app starts.
START = 60

pytestmark = pytest.mark.skipif(
    not (
        in_container()
        and shutil.which("sway")
        and Path("/system/bin/app_process64").exists()
        and HELLO.exists()
    ),
    reason="needs the desktop's container with Android in it, and tools/kd build: tools/kd test",
)

# The helper as `kite-droid` starts it, told that it is in a container (boxed.for_a_container).
HELPER = """
import os, socket, sys
sys.path[:0] = [{host!r}, {tools!r}]
if "--as-systemd" in sys.argv:
    # Before anything of GTK is loaded: it connects to the desktop at once, and may get descriptor 3.
    from kitedroid import paths
    folder = paths.find().sockets
    folder.mkdir(parents=True, exist_ok=True)
    listening = socket.socket(socket.AF_UNIX)
    listening.bind(str(folder / "control.sock"))
    listening.listen()
    os.dup2(listening.fileno(), 3)
    os.environ.update(LISTEN_PID=str(os.getpid()), LISTEN_FDS="1")
import boxed
from kitedroid import daemon
# This computer may really be short of memory while the tests run, and apps would be ended for it.
daemon.pressure.PRESSURE = "/nowhere"
sys.exit(daemon.serve(change=boxed.for_a_container))
"""


class Home:
    """A person's folders, with Android's parts in them, and `kite-droid` in them."""

    def __init__(self, folder: Path, desk: Desk) -> None:
        self.desk = desk
        self.data = folder / "data"
        android = self.data / "kite-droid/android"
        android.mkdir(parents=True)
        for name, place in (
            ("system", "/system"),
            ("apex", "/apex"),
            ("product", "/product"),
            ("prepared", os.environ["KD_PREPARED"]),
            ("kite-droid.jar", os.environ["CLASSPATH"]),
            ("native", os.environ["KD_NATIVE"]),
        ):
            (android / name).symlink_to(place)
        if (ROOT / "build/bridge").is_dir():
            (android / "bridge").symlink_to(ROOT / "build/bridge")
        self.parts = toolbox.Parts.find(android)
        self.library = library.Library(self.data / "kite-droid/apps")
        self.menu = desktop_entry.Menu(self.data)
        desk.programs.environment |= {
            "HOME": str(folder),
            "XDG_DATA_HOME": str(self.data),
            "XDG_STATE_HOME": str(folder / "state"),
            "XDG_CONFIG_HOME": str(folder / "config"),
            "PYTHONPATH": str(ROOT / "host"),
        }
        command = folder / "bin/kite-droid"
        command.parent.mkdir()
        command.write_text(f'#!/bin/sh\nexec {sys.executable} -m kitedroid.cli "$@"\n')
        command.chmod(0o755)
        desk.programs.environment["PATH"] = f"{command.parent}:{desk.programs.environment['PATH']}"
        self.helper = folder / "helper.py"
        self.helper.write_text(HELPER.format(host=str(ROOT / "host"), tools=str(ROOT / "tools")))

    def install(self, package: Path) -> str:
        tools = toolbox.Toolbox(self.parts, "en", change=boxed.for_a_container)
        return install.install(package, self.library, tools, lambda _: True, self.menu)

    def start_helper(self, *words: str) -> None:
        self.desk.start([sys.executable, str(self.helper), *words], name="helper")
        link = Path(self.desk.programs.environment["XDG_RUNTIME_DIR"], "kite-droid/control.sock")
        wait_for(link.exists, "the helper's socket")

    def open_entry(self, app: str, fails: bool = False) -> str:
        """What a menu does with a click. Gives what it said."""
        lines = self.menu.entry(app).read_text().splitlines()
        command = shlex.split(next(line for line in lines if line.startswith("Exec="))[5:])
        # A menu puts the files there that it opens, and here there are none.
        command = [word for word in command if word not in ("%u", "%U", "%f", "%F")]
        done = subprocess.run(
            command,
            env=self.desk.programs.environment,
            capture_output=True,
            text=True,
            timeout=START,
            check=False,
        )
        assert (done.returncode != 0) == fails, done.stderr + self.desk.log("helper")
        return done.stderr


def app_ids(desk: Desk) -> list[str]:
    tree = [json.loads(desk.run(["swaymsg", "-t", "get_tree"]))]
    found = []
    while tree:
        node = tree.pop()
        tree += node.get("nodes", []) + node.get("floating_nodes", [])
        if node.get("pid"):
            found.append(node.get("app_id"))
    return found


def box_processes(desk: Desk, app: str) -> list[int]:
    """The processes of the app's box, by what is mapped into them."""
    found = []
    for name in os.listdir("/proc"):
        try:
            if name.isdigit() and f"/data/app/{app}/" in Path(f"/proc/{name}/maps").read_text():
                found.append(int(name))
        except OSError:
            pass
    return found


@pytest.fixture
def desk():
    with Desk(gpu=RENDER_NODE.exists()) as it:
        yield it


@pytest.fixture
def home(tmp_path, desk) -> Home:
    return Home(tmp_path, desk)


def pastas() -> list[int]:
    """The running `pasta` processes, those that have ended and wait to be collected not counted."""
    found = []
    for name in os.listdir("/proc"):
        try:
            said = Path("/proc", name, "stat").read_text()
        except OSError:
            continue
        program, after = said.partition("(")[2].rsplit(")", 1)
        if program.startswith("pasta") and after.split()[0] != "Z":
            found.append(int(name))
    return found


@pytest.mark.parametrize(
    "setting, networked", [((), True), (("--app", APP), False), ((), False)], ids=["on", "app", "all"]
)
def test_a_network_is_made_only_for_who_may_have_one(home, desk, request, setting, networked):
    home.install(HELLO)
    if not networked:
        words = ["kite-droid", "settings", "network", "off", *setting]
        subprocess.run(words, env=desk.programs.environment, check=True, capture_output=True)
    home.start_helper()
    home.open_entry(APP)
    wait_for(lambda: box_processes(desk, APP), "the app")
    Person(desk).find_text("Hello from kite-droid", START)
    assert len(pastas()) == (1 if networked else 0)
    words = ["kite-droid", "stop", "--now", APP]
    subprocess.run(words, env=desk.programs.environment, check=True, capture_output=True)
    wait_for(lambda: not pastas(), "pasta to go")


def test_an_entry_starts_its_app_once_and_the_helper_ends_after_it(home, desk):
    assert home.install(HELLO) == APP
    home.start_helper()
    home.open_entry(APP)
    # `run` answers when the app has drawn: the window is there, and it is marked as started.
    assert app_ids(desk) == [f"kite-droid-{APP}"]
    assert (home.library.current(APP) / "started").exists()
    home.open_entry(APP)
    assert app_ids(desk) == [f"kite-droid-{APP}"]
    # The code prepared at install is the code that runs.
    assert any(
        f"/data/app/{APP}/oat/x86_64/base.odex" in Path(f"/proc/{pid}/maps").read_text()
        for pid in box_processes(desk, APP)
    )
    # A removal ends it first and takes the entry with it.
    done = subprocess.run(
        ["kite-droid", "remove", APP],
        env=desk.programs.environment,
        capture_output=True,
        text=True,
        timeout=START,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert not home.menu.entry(APP).exists() and home.library.installed() == []
    assert not home.library.folder(APP).exists() and not box_processes(desk, APP)
    wait_for(lambda: not desk.windows(), "the window to go")
    # Ten seconds after the last app.
    helper = desk.programs.started[desk.pid_of("helper")]
    assert helper.wait(20) == 0, desk.log("helper")


def test_with_systemds_socket_two_starts_at_once_are_one_app(home, desk):
    home.install(HELLO)
    home.start_helper("--as-systemd")
    env = desk.programs.environment
    two = [
        subprocess.Popen(["kite-droid", "run", APP], env=env, stderr=subprocess.PIPE, text=True)
        for _ in range(2)
    ]
    for one in two:
        _, said = one.communicate(timeout=START)
        assert one.returncode == 0, said + desk.log("helper")
    assert len(app_ids(desk)) == 1
    desk.run(["kite-droid", "stop", APP])
    wait_for(lambda: not box_processes(desk, APP), "the box to end")


def test_an_app_that_cannot_start_says_so_and_keeps_the_one_before(home, desk):
    home.install(HELLO)
    home.library.started(APP, home.library.current(APP))
    version = home.library.current(APP)
    home.library.add(APP, broken(home, version))
    home.start_helper()
    done = subprocess.run(
        ["kite-droid", "run", APP],
        env=desk.programs.environment,
        capture_output=True,
        text=True,
        timeout=START,
        check=False,
    )
    assert done.returncode == 1 and "did not start" in done.stderr, done.stderr
    assert "version before it is still kept" in done.stderr
    assert (home.library.folder(APP) / "previous").resolve() == version.resolve()
    wait_for(desk.windows, "the notice that says so")


def broken(home: Home, version: Path) -> Path:
    """A new version whose package is no package."""
    made = version.parent.parent / "made"
    made.mkdir()
    shutil.copy(version / "info.json", made)
    (made / "base.apk").write_bytes(b"not an apk")
    return made


def test_the_entries_of_the_real_apps_are_accepted(home, tmp_path):
    packages = sorted(CACHE.glob("*.apk"))
    if not packages:
        pytest.skip("tests/apps/fetch.py has not fetched them")
    tools = toolbox.Toolbox(home.parts, "en", change=boxed.for_a_container)
    for number, package in enumerate([*packages, HELLO]):
        out = tmp_path / f"said{number}"
        out.mkdir()
        said = tools.inspect([package], out)
        info = {"label": said.app.label, "labels": said.app.labels, "category": said.app.category}
        entry = tmp_path / f"kite-droid-{said.parts[0].package}.desktop"
        entry.write_text(desktop_entry.render(said.parts[0].package, info))
        check = ["desktop-file-validate", entry]
        checked = subprocess.run(check, capture_output=True, text=True, check=False)
        assert checked.returncode == 0, f"{package.name}: {checked.stdout}"


def test_a_window_closed_before_the_first_picture_goes_at_once(home, desk):
    """The app has said hello and draws nothing yet: closing the window is the person's wish, no failure."""
    answers, forgotten = [], []
    app = daemon.Installed.__new__(daemon.Installed)
    app.shown = app.failed = False
    app.title, app.connection, app.waiting = "Slow", mock.Mock(), [answers.append]
    app.helper = mock.Mock(forget=forgotten.append)
    app._shut()
    assert forgotten == [app] and "was closed" in answers[0]["why"]


def running_app(**parts) -> daemon.Installed:
    app = daemon.Installed.__new__(daemon.Installed)
    app.app, app.title, app.version_name = APP, "App", "1.0"
    app.shown, app.closing, app.failed, app.timers = True, False, False, {}
    app.helper, app.connection, app.answering = mock.Mock(), mock.Mock(), mock.Mock()
    app.window, app.after, app.stoppers = None, [], []
    app.files = app.desktop = app.permissions = app.camera = app.sound = app.screen = None
    app.notices, app.sharing, app.monitor = [], None, None
    app.posted = {}
    app.player = app.media_posted = app.media_picture = None
    vars(app).update(parts)
    return app


def helper_that_asks(tmp_path, monkeypatch, **parts):
    helper = daemon.Helper.__new__(daemon.Helper)
    helper.library, helper._rest, helper.questions, helper.apps = mock.Mock(), mock.Mock(), {}, {}
    helper.notes, helper.scheduler = mock.Mock(), mock.Mock()
    helper.library.folder.return_value = tmp_path
    helper.library.info.return_value = {"label": "Parts"}
    vars(helper).update(parts)
    monkeypatch.setattr(daemon.life, "Notice", mock.Mock())
    return helper


def test_the_background_question_waits_for_its_turn_and_goes_with_its_app(tmp_path, monkeypatch):
    full = mock.Mock()
    full.window.fills_the_screen.return_value = True
    helper = helper_that_asks(tmp_path, monkeypatch, apps={"org.other": full})
    helper.ask_background(APP)
    assert not helper.questions, "not over a window that fills the screen"
    full.window.fills_the_screen.return_value = False
    helper.ask_background(APP)
    shown = helper.questions[APP]
    helper.ask_background("org.other")
    assert list(helper.questions) == [APP], "one at a time"
    helper.stopped_by_the_person(APP)
    assert shown.destroy.called and not helper.questions
    helper.ask_background(APP)
    helper._answered(APP, "")
    helper.ask_background(APP)
    assert not helper.questions, "closed without an answer it is not put again"


def test_an_app_that_never_stops_posting_has_its_settings_read_a_few_times_a_second(tmp_path):
    app = running_app(timers={}, posted={}, held_notes={}, kept=tmp_path / "settings.json", title="One")
    app.tell_unseen = mock.Mock()
    words = {"title": "t", "text": "", "channel": "c", "buttons": ()}
    for number in range(500):
        app.notified(daemon.Notify(key=f"{number % 3}:", channel_name=str(number), words=words))
    assert app.helper.may_notify.call_count == 1 and len(app.posted) == 3
    daemon.GLib.source_remove(app.timers["notes"])
    assert app._notes_due() and app.helper.may_notify.call_count == 2
    assert not app._notes_due() and not app.timers, "no timer where nothing comes"


def test_an_app_that_is_closing_gets_no_player_back():
    app = running_app(timers={}, closing=True)
    last = mock.Mock(same=False)
    app.media_said(last)
    last.close.assert_called_once_with()
    assert app.player is None and not app.timers


def test_while_something_is_deleted_nothing_starts_and_no_second_deletion():
    helper = daemon.Helper.__new__(daemon.Helper)
    helper.busy, helper.apps, helper._rest, helper.ended = set(), {}, mock.Mock(), None
    assert helper.hold_app(APP) and not helper.hold_app(APP)
    with mock.patch.object(daemon, "Installed") as started:
        with pytest.raises(daemon.Problem, match="being deleted"):
            helper.run(APP, "", mock.Mock())
        assert not started.called
        helper.release_app(APP)
        helper.run(APP, "", mock.Mock())
        assert started.called


def test_a_stop_calls_off_the_start_that_waits_for_the_end():
    started, answers = mock.Mock(), []
    app = running_app(closing=True, after=[(started, answers.append)])
    app.stop(False, lambda said: None)
    assert not app.after and not started.called and "was stopped" in answers[0]["why"]


def test_a_resting_app_that_is_restarted_does_start_again():
    """One that has saved is gone within `close` itself."""
    app = running_app()
    app.close = lambda: [then() for then, _ in app.after]
    app.restart()()
    assert app.helper.take.call_args.args[0] == {"do": "run", "app": APP}


def test_while_the_helper_ends_no_app_starts():
    helper = daemon.Helper.__new__(daemon.Helper)
    helper.ended, helper.busy, helper.apps = mock.Mock(), set(), {}
    with pytest.raises(daemon.Problem, match="is ending"):
        helper.run(APP, "", mock.Mock())


def test_an_app_whose_window_is_closed_opens_no_other():
    door, questions = mock.Mock(), mock.Mock()
    questions.holds.return_value = (["camera"], [])
    app = running_app(
        files=door, permissions=questions, unanswered=set(), carrying=set(), busy_told=False, greeted=True
    )
    said = app.connection.send
    pick = daemon.FileRequest(5, "pick")
    permit = daemon.PermitRequest(6, ("camera",))
    app.away = True
    app._take(pick)
    app._take(permit)
    assert not door.handle.called and not questions.request.called
    assert [call.args[0]["ok"] for call in said.call_args_list] == [False, True]
    app.away = False
    app._take(pick)
    app._take(permit)
    assert door.handle.called and questions.request.called


def test_nothing_is_taken_before_hello():
    app = running_app(greeted=False, shown=False, background=True)
    for early in (daemon.Ready(), daemon.NoScreens(), daemon.Saved(1)):
        with pytest.raises(daemon.BadMessage, match="before hello"):
            app._take(early)
    assert not app.shown


def test_requests_with_files_are_few_at_once():
    app = running_app(unanswered=set(), carrying=set(), busy_told=False, greeted=True)
    app.outward, app.files = mock.Mock(), mock.Mock()
    asked, rest = [], []
    for number in range(daemon.CARRYING_AT_MOST + 2):
        read, write = os.pipe()
        rest.append(write)
        asked.append(daemon.messages.OutwardRequest(number, "share", files=(read,)))
        app._take(asked[-1])
    refused = [call.args[0] for call in app.connection.send.call_args_list]
    assert [(one["id"], one["why"]) for one in refused] == [(4, "busy"), (5, "busy")]
    assert not asked[4].files and not asked[5].files, "closed at once"
    app.push({"id": 0, "ok": True})
    assert len(app.carrying) == daemon.CARRYING_AT_MOST - 1
    with pytest.raises(daemon.BadMessage, match="still open"):
        app._take(daemon.FileRequest(1, "kept"))
    for message in asked:
        message.close()
    for handle in rest:
        os.close(handle)


def shared_picture(number: int, side: int) -> daemon.messages.Shm:
    handle = os.memfd_create("picture", os.MFD_ALLOW_SEALING)
    os.ftruncate(handle, 4 * side * side)
    return daemon.messages.Shm(0, number, side, side, 0, 4 * side, files=(handle,))


def test_the_memory_an_app_shares_has_a_limit_with_what_it_gave_up():
    """Holes in it cost the app nothing, and us all of it once it is drawn."""
    of_app = mock.Mock(held={}, kept=set())
    of_app._close_if_unused = partial(layers.Layers._close_if_unused, of_app)
    announce, forget = partial(layers.Layers.announce, of_app), partial(layers.Layers.forget, of_app)
    for number in range(4):
        announce(shared_picture(number, 8192))
    with pytest.raises(daemon.BadMessage, match="too much shared memory"):
        announce(shared_picture(4, 64))
    of_app.held[0, 0].textures = 1
    forget(daemon.messages.Unbuffer(0, 0))
    with pytest.raises(daemon.BadMessage, match="too much shared memory"):
        announce(shared_picture(4, 64))
    forget(daemon.messages.Unbuffer(0, 1))
    announce(shared_picture(4, 64))
    assert len(of_app.kept) == 4


def test_an_app_that_stops_after_its_window_was_closed_shows_no_notice():
    app = running_app(away=True, killed=False, output=bytearray(), running=mock.Mock())
    app.running.process.wait.return_value = 139
    app._take_output, app._tell, app._note = mock.Mock(), mock.Mock(), mock.Mock()
    app._exited()
    assert app._note.called and app.helper.forget.called and not app._tell.called


def test_the_log_says_why_the_desktop_closed_an_app():
    noted = []
    app = running_app()
    app._note = noted.append
    app._closed("more than the desktop could map")
    daemon.GLib.source_remove(app.timers["end"])
    assert "more than the desktop could map" in noted[0]


@pytest.mark.parametrize(
    "code, printed, killed, told",
    [
        (0, b"\nKD-CRASH native\nSIGSEGV", False, False),
        (139, b"\nKD-CRASH native\nSIGSEGV", False, True),
        (1, b"", False, True),
        (137, b"", True, False),
    ],
    ids=["ended well", "crashed", "failed", "ended by us"],
)
def test_only_an_app_that_ends_by_a_fault_is_said_to_have_stopped(code, printed, killed, told):
    app = running_app(killed=killed, output=bytearray(printed), running=mock.Mock())
    app.running.process.wait.return_value = code
    app._take_output, app._tell = mock.Mock(), mock.Mock()
    app._exited()
    assert app._tell.called == told and app.helper.forget.called != told


@pytest.mark.parametrize(
    "away, frozen, service, background, hears",
    [
        (False, False, False, False, True),
        (True, False, False, True, False),
        (True, False, True, False, False),
        (True, False, True, True, True),
        (True, True, True, True, False),
    ],
    ids=["seen", "unseen, no service", "unseen, no yes", "a recorder at work", "frozen"],
)
def test_who_hears_the_microphone_unseen(monkeypatch, away, frozen, service, background, hears):
    monkeypatch.setattr(daemon.permissions, "allows", lambda *_: True)
    monkeypatch.setattr(daemon.settings, "load", lambda _: {"background": background})
    app = running_app(away=away, frozen=frozen, mic_claim=service, kept=None, asked=())
    assert app._may_hear() is hears
