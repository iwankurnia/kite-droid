"""`kite-droidd`: the one helper of a person on the desktop's side. It starts installed apps in their boxes,
with a window for each, and ends ten seconds after the last of them.

    python3 -m kitedroid.daemon                       # the helper: systemd's socket, or one of its own
    python3 -m kitedroid.daemon --app SOCKET APP_ID TITLE [--app ...]        # for development

For each app it listens on a socket of the app's own before the app starts, so the socket itself says who is
asking (docs/PROTOCOL.md). `kite-droid` talks to it on another one (client.py), which no box can reach.
Everything is done on the GLib main loop: it waits, and never looks again and again. That loop's thread is
the main one, which lives as long as any box (`--die-with-parent`, box.start).
"""

import argparse
import contextlib
import errno
import fcntl
import importlib.util
import json
import locale
import math
import os
import resource
import secrets
import shutil
import signal
import socket
import struct
import sys
import time
from collections import deque
from collections.abc import Callable
from functools import partial
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
# Without it a window's surface is only a GdkToplevel to Python, with no way to name it (T94).
gi.require_version("GdkWayland", "4.0")
gi.require_version("Graphene", "1.0")
# Where it is there: the window's number on X11 is asked of it.
with contextlib.suppress(ValueError):
    gi.require_version("GdkX11", "4.0")
    from gi.repository import GdkX11  # noqa: F401
from gi.repository import Gdk, Gio, GLib, Gtk

from . import (
    autostart,
    box,
    certificates,
    children,
    client,
    clipboard,
    connectivity,
    hostlibs,
    icons,
    incoming,
    keeper,
    life,
    life_rules,
    logs,
    manage,
    messages,
    mpris,
    names,
    network,
    notifications,
    paths,
    permissions,
    pressure,
    schedule,
    scheduler,
    settings,
    setup,
    share,
    wakeup,
)
from .backends.generic import Generic
from .connection import READ_LAST, Connection, Descriptor
from .desktop_entry import Menu
from .door import camera, media, opening
from .door.camera import Camera
from .door.files import OWN, Chooser, Files, Pick
from .door.screen import NOT_GIVEN, Screen
from .door.sound import Sound
from .door.store import Store
from .door.trash import Wastebasket
from .door.worker import Worker
from .drag import Drag
from .library import Library, package_files
from .life_rules import Change, State, Wake, Why
from .messages import (
    Alarm,
    BadMessage,
    CameraRequest,
    ChildRequest,
    ClipRequest,
    FileRequest,
    ForegroundService,
    Hello,
    Job,
    JobDone,
    Media,
    Message,
    NoScreens,
    Notify,
    OutwardRequest,
    PermitRequest,
    Pong,
    Present,
    Ready,
    Saved,
    ScreenRequest,
    SoundRequest,
    UnknownRequest,
    Unnotify,
    Unschedule,
)
from .outward import Outward, Shared
from .paths import Problem, check_app_id
from .portal import Portal
from .theme import Theme
from .toolbox import Parts
from .ui import app_settings
from .window import AppWindow

IDLE_SECONDS = 10
# How long an app has to show its first picture before the one who asked is told.
START_SECONDS = 60
# How long an app has to end by itself, once its link is closed.
END_SECONDS = 5
# How long the buttons of a question about the person's folders cannot be pressed.
ASK_WAIT_MS = 1000
# After `withdrawn`, how long the app has before it is ended (T26).
WITHDRAWN_SECONDS = 2
# Alarms and jobs that wait for an app to be ready.
EVENTS_AT_MOST = 200
# Requests of one app with files (up to 16 each) that are open at once.
CARRYING_AT_MOST = 4
# Open files of the helper: each app may have up to 1024 for its pictures (256 buffers of up to four parts),
# and the usual limit is 1024 for all of them. Without room, the next app to send one would be cut off.
FILES_AT_MOST = 65536
# What an app says of its alarms and jobs.
PLANS = (Alarm, Job, JobDone, Unschedule)
# How often an app that is being changed is looked at, when something of it is due.
BUSY_SECONDS = 2
# Buffers given back to a frozen app that are remembered: more than it can have under way.
GIVEN_BACK_AT_MOST = 512
# How often what an app says of its notifications is looked at, each time the latest of each.
NOTES_MS = 250
# In an installed app's folder, which the app does not see: its next start takes up nothing saved.
STOPPED = autostart.STOPPED
# How long the lines of a log may wait in memory.
LOG_SECONDS = 5
# How much of what an app's box printed is kept: the words of a crash are at its end.
TAIL = 16 * 1024
# What the person does that the app has to come to. Not a pointer that only moves.
TOUCHES = frozenset((0, 1, 5, 6))
# Android's ACTION_DOWN and ACTION_POINTER_DOWN.
PRESSES = frozenset((0, 5))
INTERNET = "android.permission.INTERNET"
RENDER_NODE = Path("/dev/dri/renderD128")


def _logd():
    """platform/logd.py, by its path (T49): it knows the form of Android's log messages."""
    path = Path(__file__).resolve().parents[2] / "platform/logd.py"
    spec = importlib.util.spec_from_file_location("kd_logd", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["kd_logd"] = module
    spec.loader.exec_module(module)
    return module


logd = _logd()


def _after(seconds: int, then: Callable[[], None]) -> Callable[[], None]:
    """A one-shot timer; what is given back ends it."""
    timer = [0]

    def fire() -> bool:
        timer[0] = 0
        then()
        return False

    timer[0] = GLib.timeout_add_seconds(seconds, fire)
    return lambda: timer[0] and GLib.source_remove(timer[0])


def user_folder(kind: str) -> str:
    """The person's folder for pictures, videos, music, downloads or documents, by the desktop's settings."""
    special = {"Pictures": "PICTURES", "Videos": "VIDEOS", "Music": "MUSIC", "Downloads": "DOWNLOAD"}
    special["Documents"] = "DOCUMENTS"
    found = GLib.get_user_special_dir(getattr(GLib.UserDirectory, f"DIRECTORY_{special[kind]}"))
    return found or os.path.join(GLib.get_home_dir(), kind)


def files_for(folder: Path, label: str, chooser: Chooser) -> Files:
    """The door for one app, which remembers in `folder` and asks the person through `chooser`."""
    home = GLib.get_home_dir()
    own = [home, *(user_folder(kind) for kind in OWN)]
    basket = Wastebasket(Path(GLib.get_user_data_dir()), own)
    # kite-droid's own: other apps' data, and what each app may do.
    found = paths.find()
    reserved = tuple(str(one) for one in (found.data, found.config, found.state))
    store = Store(folder / "kept.json")
    cache = os.path.join(GLib.get_user_cache_dir(), "thumbnails")
    return Files(store, label, user_folder, basket, chooser, run=Worker(), reserved=reserved, cache=cache)


def _in_seconds(seconds: float, then: Callable[[], None]) -> Callable[[], None]:
    """A one-shot timer of any length; what is given back ends it."""
    timer = [0]

    def fire() -> bool:
        timer[0] = 0
        then()
        return False

    timer[0] = GLib.timeout_add(max(1, int(seconds * 1000)), fire)
    return lambda: timer[0] and GLib.source_remove(timer[0])


def _unheard(_: dict) -> None:
    """Nobody asked for this start, and nobody waits to hear how it went."""


def _later(then: Callable[[], object], delay: int = 0) -> None:
    """On the main loop, from any thread."""
    if delay:
        GLib.timeout_add(delay, then)
    else:
        GLib.idle_add(then)


def _pressed(message: dict) -> bool:
    """Whether this is the person pressing something, not the pointer passing by."""
    kind = message.get("ev")
    if kind == "touch":
        return message["action"] in PRESSES
    return kind in ("text", "back") or (kind == "key" and message["down"] and not message["repeat"])


class App:
    """One app's socket, connection and window."""

    # Closed by the person; frozen; has a service for the microphone or the screen. Of an app that
    # is not installed only the last changes, if ever.
    away = frozen = mic_claim = screen_claim = False

    def __init__(self, path: str, app_id: str, title: str, theme: Theme, gone: Callable) -> None:
        self.theme = theme
        self.path, self.app_id, self.title, self.gone = path, app_id, title, gone
        self.connection: Connection | None = None
        self.window: AppWindow | None = None
        self.drag: Drag | None = None
        self.files: Files | None = None
        self.sound: Sound | None = None
        self.camera: Camera | None = None
        self.screen: Screen | None = None
        self.desktop: Generic | None = None
        self.permissions: permissions.Permissions | None = None
        self.monitor: Gio.FileMonitor | None = None
        # The timer after which an app that lost a permission is ended.
        self.ending = 0
        self.notices: list[life.Notice] = []
        self.sharing: share.Window | None = None
        self.welcomed = False
        self.greeted = False
        # The numbers of the app's requests that have no answer yet.
        self.unanswered: set[int] = set()
        # Those among them that came with files, which stay open here until they are copied.
        self.carrying: set[int] = set()
        self.listening = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.listening.bind(path)
        self.listening.listen(1)
        self.accepting = GLib.unix_fd_add_full(
            GLib.PRIORITY_DEFAULT, self.listening.fileno(), GLib.IOCondition.IN, self._accept
        )

    def _accept(self, *_: object) -> bool:
        link, _address = self.listening.accept()
        self.connection = Connection(link, self._take, self._closed)
        self.accepting = 0
        # One connection for each app: nobody else gets in.
        self._stop_listening()
        return False

    def _stop_listening(self) -> None:
        if self.accepting:
            GLib.source_remove(self.accepting)
            self.accepting = 0
        self.listening.close()
        with contextlib.suppress(FileNotFoundError):
            os.unlink(self.path)

    def open_files(
        self, folder: Path, label: str, asked: tuple[str, ...] | None = None, outgoing: Path | None = None
    ) -> None:
        """The door to the person's files, with the desktop's file window for this app. `asked` is what the
        app asks for in its manifest, None where nothing says."""
        self.desktop = Generic(Portal(self.app_id), label, self._name_window)
        self.files = files_for(folder, label, self.desktop.choose_files)
        self.files.later = _later
        copies = opening.Copies(outgoing or folder.parent / "outgoing")
        self.outward = Outward(
            copies, self.files.run, self.desktop, self._share, settings=self._settings_window
        )
        self.clipboard = clipboard.Clipboard(
            self._focused,
            self.files.run,
            self.files,
            copies,
            lambda: Gdk.Display.get_default().get_clipboard(),
        )
        # Which of the person's folders, decided once: a running app keeps what it began with.
        kept = folder / "settings.json"
        allowed = settings.load(kept)
        chosen = {one.theirs: settings.chosen_folder(kept, name) for name, one in media.KINDS.items()}
        chosen = {kind: media.unmoved(path) for kind, path in chosen.items() if path}
        self.shared = media.shared(
            allowed, asked, lambda kind: chosen.get(kind) or user_folder(kind), self.files.off_limits
        )
        # What is taken back while the app runs ends it: `had` is what it may be using.
        self.kept, self.asked = kept, asked
        self.had = permissions.held(kept, asked)
        self.monitor = Gio.File.new_for_path(str(kept)).monitor_file(Gio.FileMonitorFlags.NONE, None)
        self.monitor.connect("changed", lambda *_: self.review())
        self.permissions = permissions.Permissions(
            kept, asked, partial(self._ask, asked), self._choose, self.files.off_limits, self._given
        )
        roots = {one.place: one.path for one in self.shared}
        own = self.files.own_folders()
        roots |= {f"own.{kind}": path for kind, path in own.items()}
        self.files.media = media.Index(roots, lambda: GLib.idle_add(self._media_changed))
        # The app's own folders are in the box too, over a shared one that holds them.
        androids = {one.theirs: one.androids for one in media.KINDS.values()}
        self.folders_in_box = self.shared + [
            media.Shown(path, f"{androids[kind]}/{os.path.basename(path)}", True)
            for kind, path in own.items()
        ]

    def reviewed(self) -> None:
        """The app's settings may have changed."""

    def review(self) -> None:
        """Looks whether something that the app had has been taken back, by whatever changed its settings."""
        self.reviewed()
        if self.camera:
            self.camera.look()
        if self.sound:
            self.sound.look()
        if self.screen:
            self.screen.look()
        if not self.monitor:
            return
        try:
            now = permissions.held(self.kept, self.asked)
        except Problem:
            # Settings that cannot be read allow nothing.
            now = {}
        lost = [name for name, folder in self.had.items() if now.get(name) != folder]
        # A device is opened at the time of use, so a yes that came from outside counts as had.
        self.had = {name: folder for name, folder in self.had.items() if name not in lost}
        self.had |= {name: folder for name, folder in now.items() if name in permissions.DEVICES}
        if not lost:
            return
        if self.permissions:
            self.permissions.close()
        for name in lost:
            if self.welcomed and self.connection:
                self.push({"ev": "withdrawn", "what": name})
        self.end_soon()

    def end_soon(self) -> None:
        """The app may still hold what was taken back: it has WITHDRAWN_SECONDS, then it is ended."""
        if not self.ending:
            self.ending = GLib.timeout_add_seconds(WITHDRAWN_SECONDS, self._ended_for_that)

    def _ended_for_that(self) -> bool:
        self.ending = 0
        self._drop("a permission was taken back")
        return False

    def _settings_window(self) -> bool:
        """Only an installed app has one."""
        return False

    def _focused(self) -> bool:
        return bool(self.window) and self.window.window.is_active()

    def targets(self, shared: Shared) -> list[tuple[str, str]]:
        """The installed apps that take what is shared; only the helper knows any."""
        return []

    def deliver_to(self, app: str, item: incoming.Item) -> None:
        """Starts another app with what was shared."""

    def _share(self, shared: Shared) -> bool:
        """The share window, or False where one is open already."""
        if share.Window.is_open():
            return False
        copies = [path for path, _ in shared.files]
        item = incoming.Item(
            paths=tuple(map(str, copies)), send=True, ours=True, text=shared.text, subject=shared.subject
        )
        self.sharing = share.Window(
            life.clean(self.title, 1),
            shared,
            self.targets(shared),
            lambda app: self.deliver_to(app, item),
            partial(self._save_shared, copies),
            lambda: self.desktop.compose_email(shared.subject, shared.text, copies),
        )
        return True

    def _save_shared(self, copies: list[Path]) -> None:
        def chosen(folders: list[tuple[str, bool]] | None, why: str = "") -> None:
            if not folders:
                return

            def job() -> str:
                try:
                    opening.copy_into(folders[0][0], copies)
                except OSError as error:
                    return error.strerror or "it failed"
                return ""

            def done(problem: str) -> None:
                if problem:
                    print(f"kite-droidd: nothing saved: {problem}", file=sys.stderr, flush=True)

            self.files.run(job, done)

        question = Pick("folder", False, (), "", headline="Choose the folder to save to")
        self.desktop.choose_files(question, chosen)

    def _ask(
        self, asked: tuple[str, ...] | None, kind: str, done: Callable[[str], None]
    ) -> Callable[[], None]:
        """The question, in a window of ours that names the app by what was installed."""
        label = life.clean(self.title, 1)
        notice: list[life.Notice] = []

        def answer(word: str) -> None:
            notice[0].destroy()
            done(word)

        buttons = [
            ("Don\u2019t allow", lambda: answer(permissions.NO)),
            ("Allow", lambda: answer(permissions.YES)),
        ]
        if kind not in permissions.DEVICES:
            buttons.insert(0, ("Choose another folder", lambda: answer(permissions.OTHER)))
        notice.append(
            life.Notice(
                self.app_id,
                *permissions.question(label, kind, asked),
                buttons,
                lambda: answer(permissions.UNANSWERED),
                focus="Don\u2019t allow",
                # So that a press or a key meant for the app does not answer.
                wait=ASK_WAIT_MS,
            )
        )
        return notice[0].destroy

    def _choose(self, kind: str, done: Callable[[str | None], None]) -> Callable[[], None]:
        name = media.KINDS[kind].theirs
        question = Pick("folder", False, (), "", headline=f"Choose the folder to show as {name}")
        return self.desktop.choose_files(question, lambda paths, why="": done(paths[0][0] if paths else None))

    def _given(self, kind: str) -> None:
        """The box was made without a folder: the app sees it from its next start."""
        now = permissions.held(self.kept, self.asked)
        if kind in now:
            self.had[kind] = now[kind]
        if kind == "camera" and self.camera:
            # Before the app hears the answer: it opens a camera at once.
            self.camera.look()
        if kind == "microphone" and self.sound:
            self.sound.look()
        if kind not in media.KINDS:
            return
        label = life.clean(self.title, 1)
        notice: list[life.Notice] = []

        def gone() -> None:
            notice[0].destroy()
            self.notices.remove(notice[0])

        buttons = [("Later", gone)]
        if again := self.restart():
            buttons.append(("Start again now", lambda: (gone(), again())))
        notice.append(
            life.Notice(
                self.app_id,
                f"{label} must start again",
                f"It sees your {media.KINDS[kind].theirs} folder once it has been closed and opened.",
                buttons,
                gone,
            )
        )
        self.notices.append(notice[0])

    def restart(self) -> Callable[[], None] | None:
        """What closes the app and opens it anew, where that can be done."""
        return None

    def _media_changed(self) -> bool:
        if self.welcomed and self.connection:
            self.push({"ev": "media"})
        return False

    def close_files(self) -> None:
        if self.screen:
            self.screen.close()
            self.screen.portal.close()
        if self.camera:
            self.camera.close()
        if self.sound:
            self.sound.close()
        if self.monitor:
            self.monitor.cancel()
            self.monitor = None
        if self.permissions:
            self.permissions.close()
        if self.sharing:
            # Its buttons need the app's part of the desktop, which goes now.
            self.sharing.close()
        if self.files:
            self.files.close()
        if self.desktop:
            self.desktop.close()

    def open_sound(self, library: Path) -> None:
        """The door to the desktop's sound, for this app alone (docs/sound.md)."""
        self.sound = Sound(library, self.app_id, self.title, self._may_hear, self.hears)

    def open_camera(self, library: Path) -> None:
        """The door to the desktop's cameras, for this app alone (docs/camera.md)."""
        self.camera = Camera(library, self.app_id, self.title, self._may_film, self.films)

    def open_screen(self, library: Path) -> None:
        """The door to sharing the screen, for this app alone (docs/screen.md)."""
        self.screen = Screen(
            library,
            self.app_id,
            self.title,
            Portal(self.app_id),
            self._export,
            self._may_share,
            self._ask_screen,
            self._screen_sign,
            self.shares,
        )

    def _export(self, then: Callable[[str, Callable[[], None]], None]) -> None:
        if self.window:
            self.window.export(then)
        else:
            then("", lambda: None)

    def _may_share(self) -> bool:
        """A frozen app gets no picture, and one whose window is closed only as for the microphone."""
        return not (self.frozen or (self.away and not (self.screen_claim and self._may_background())))

    def _ask_screen(self, said: Callable[[bool], None]) -> Callable[[], None]:
        """Ours, by the app's name, before the desktop's: some of those ask nothing (T27). Never kept."""
        label = life.named(self.title, self.app_id)
        notice: list[life.Notice] = []

        def answer(yes: bool) -> None:
            notice[0].destroy()
            said(yes)

        notice.append(
            life.Notice(
                self.app_id,
                f"Let {label} see your screen?",
                "It sees everything on what you pick next, also other windows and notifications, "
                "until you or the app stop it.",
                [("Don\u2019t share", lambda: answer(False)), ("Share screen", lambda: answer(True))],
                lambda: answer(False),
                focus="Don\u2019t share",
                wait=ASK_WAIT_MS,
            )
        )
        return notice[0].destroy

    def _screen_sign(self, stop: Callable[[], None]) -> Callable[[], None]:
        """A window of ours for as long as the screen is shared: the desktop may have no sign of its own."""
        label = life.named(self.title, self.app_id)
        notice = life.Notice(
            self.app_id,
            f"{label} is sharing your screen",
            "Other windows and notifications can be seen.",
            [("Stop", stop)],
            stop,
        )
        return notice.destroy

    def shares(self, on: bool) -> None:
        """The screen has begun or stopped to be shared."""

    def _screen_service(self, on: bool) -> None:
        """The app has, or has no more, a foreground service for sharing the screen; without it the share is
        over."""
        had, self.screen_claim = self.screen_claim, on
        if had and not on and self.screen:
            self.screen.stop()

    def _screen_request(self, request: ScreenRequest) -> None:
        screen = self.screen
        if not screen:
            self._reply({"id": request.id, "ok": False, "why": "the screen cannot be shared here"}, None)
        elif request.do == "start" and self.away:
            # An app whose window is closed puts no other before the person, whatever services it has.
            self._reply({"id": request.id, "ok": False, "why": NOT_GIVEN}, None)
        elif request.do == "start":
            screen.start(lambda answer, file: self._reply({"id": request.id, **answer}, file))
        else:
            # Only with a foreground service for it, as on Android, and then the helper lets pictures through.
            ok = self.screen_claim and screen.show()
            self._reply({"id": request.id, "ok": ok, "why": "" if ok else "the screen is not shared"}, None)

    def _may_film(self) -> bool:
        try:
            return permissions.allows(self.kept, self.asked, "camera")
        except Problem:
            # Settings that cannot be read allow nothing.
            return False

    def _may_hear(self) -> bool:
        """An app that the person does not see hears only with a service for it and the person's yes to its
        running in the background; a frozen one never (docs/life.md)."""
        if self.frozen or (self.away and not (self.mic_claim and self._may_background())):
            return False
        try:
            return permissions.allows(self.kept, self.asked, "microphone")
        except Problem:
            return False

    def _may_background(self) -> bool:
        try:
            return bool(settings.load(self.kept)["background"])
        except Problem:
            return False

    def hears(self, on: bool) -> None:
        """The app has begun or stopped to hear the microphone, as the desktop's side sees it."""

    def senses(self) -> None:
        """Who sees the app has changed: its cameras and its microphone follow."""
        if self.camera:
            self.camera.show(not (self.away or self.frozen))
        if self.sound:
            self.sound.look()
        if self.screen:
            self.screen.look()

    def films(self, on: bool) -> None:
        """The app has begun or stopped to film, as the desktop's side sees it."""

    def _name_window(self, then: Callable[[str, Callable[[], None]], None]) -> None:
        if self.window:
            self.window.export(then)
        else:
            then("", lambda: None)

    def open_window(self, token: str = "", unseen: bool = False) -> AppWindow:
        window = AppWindow(
            self.app_id, self.title, self._send, self._shut, self._drop, self.theme, token, unseen
        )
        if self.files:
            self.drag = Drag(window, self.clipboard, self._tell)
        return window

    def _tell(self, event: dict, handle: int | None = None) -> None:
        """An event that may carry a file."""
        if self.welcomed:
            self._reply(event, handle)
        elif handle is not None:
            os.close(handle)

    def _send(self, message: dict) -> None:
        if self.files and _pressed(message):
            self.files.touched()
            self.outward.pressed()
            self.clipboard.pressed()
        # Nothing before the answer to `hello`.
        if self.welcomed and self.connection:
            self.push(message)

    def push(self, message: dict, carried: socket.socket | Descriptor | None = None) -> None:
        """Every word to the app goes through here."""
        if "id" in message:
            self.unanswered.discard(message["id"])
            self.carrying.discard(message["id"])
            self.note_busy()
        if self.connection:
            self.connection.send(message, carried)
        elif carried:
            carried.close()

    def note_busy(self) -> None:
        """What the app asked for may have an end now, or a beginning."""

    def _drop(self, why: str) -> None:
        if self.connection:
            self.connection.close(why)

    def _take(self, message: Message) -> None:
        if isinstance(message, Hello):
            if self.greeted:
                raise BadMessage("hello twice")
            self.greeted = True
            if not self.window:
                self.window = self.open_window()
            self.window.about(lambda state: self._welcome(message, state))
        elif not self.greeted:
            raise BadMessage("something before hello")
        if not isinstance(message, Hello) and (number := getattr(message, "id", None)) is not None:
            if number in self.unanswered:
                raise BadMessage("a request with the number of one that is still open")
            if message.files and len(self.carrying) >= CARRYING_AT_MOST:
                message.close()
                self.push({"id": number, "ok": False, "why": "busy", "errno": errno.EBUSY})
                return
            self.unanswered.add(number)
            if message.files:
                self.carrying.add(number)
            self.note_busy()
        if isinstance(message, Hello):
            pass
        elif isinstance(message, ChildRequest):
            self.child(message.id)
        elif isinstance(message, PermitRequest):
            self._permit(message)
        elif isinstance(message, FileRequest):
            if self.files:
                self.files.handle(message, self._reply)
            else:
                self._reply({"id": message.id, "ok": False, "why": "no files here", "errno": 0}, None)
        elif isinstance(message, SoundRequest):
            if self.sound:
                answer, connection = self.sound.connection()
                self._reply({"id": message.id, **answer}, connection)
            else:
                self._reply({"id": message.id, "ok": False, "why": "no sound here", "errno": 0}, None)
        elif isinstance(message, ScreenRequest):
            self._screen_request(message)
        elif isinstance(message, CameraRequest):
            if self.camera:
                answer, connection = self.camera.connection()
                self._reply({"id": message.id, **answer}, connection)
            else:
                self._reply({"id": message.id, "ok": False, "why": "no cameras here", "errno": 0}, None)
        elif isinstance(message, ClipRequest):
            self._clip(message)
        elif isinstance(message, OutwardRequest):
            if self.files:
                self.outward.take(message, lambda answer: self._reply(answer, None))
            else:
                message.close()
                self._reply({"id": message.id, "ok": False, "why": "no files here"}, None)
        elif isinstance(message, ForegroundService):
            # Such an app has no life of its own, but a share of the screen still needs its service.
            self._screen_service(message.screen)
        elif isinstance(message, (Media, NoScreens, Notify, Unnotify, *PLANS)):
            # Only an installed app has a life of its own, notifications, a player and alarms (`Installed`).
            message.close()
        elif isinstance(message, UnknownRequest):
            self.push({"id": message.id, "ok": False, "why": "unknown", "errno": 0})
        else:
            self.window.take(message)
            if isinstance(message, Present):
                self.drawn()

    def _clip(self, request: ClipRequest) -> None:
        if not self.drag:
            request.close()
            self._reply({"id": request.id, "ok": False, "why": "no files here"}, None)
        elif request.do != "drag-start":
            self.clipboard.take(request, self._reply)
        else:

            def answer(why: str) -> None:
                self._reply({"id": request.id, "ok": not why, **({"why": why} if why else {})}, None)

            self.drag.start(request, answer)

    def _permit(self, request: PermitRequest) -> None:
        def answer(allowed: list[str], again: list[str]) -> None:
            self._reply({"id": request.id, "ok": True, "allowed": allowed, "again": again}, None)

        if self.permissions:
            self.permissions.request(request.what, answer)
        else:
            answer([], [])

    def _reply(self, answer: dict, handle: int | None) -> None:
        carried = None if handle is None else Descriptor(handle)
        self.push(answer, carried)

    def drawn(self) -> None:
        """The app has sent a picture."""

    def child(self, number: int) -> None:
        """The app wants one more process: only an installed app's helper can make one."""
        self.push({"id": number, "ok": False, "why": "no second process here"})

    def start_words(self) -> dict:
        """What the welcome says of how this start was asked for."""
        return {}

    def _welcome(self, hello: Hello, state: dict) -> None:
        if not self.connection:
            return
        name = (locale.getlocale()[0] or "en_GB").replace("_", "-")
        fresh = self.to_be_fresh()
        self.push(
            {
                **self.start_words(),
                "fresh": fresh,
                "id": hello.id,
                "ok": True,
                "version": min(hello.version, messages.VERSION),
                "features": ["files"] if self.files else [],
                "density": state["density"],
                "size": [state["w"], state["h"]],
                "dark": state["dark"],
                "font": state["font"],
                "locale": name,
            }
        )
        self.welcomed = True
        self.greeting()

    def greeting(self) -> None:
        """What else the app is told once it is welcomed."""

    def to_be_fresh(self) -> bool:
        """Whether the app is to start without what it had saved; asked once."""
        return False

    def _shut(self) -> None:
        self._drop("the window was closed")

    def _closed(self, why: str) -> None:
        print(f"kite-droidd: {self.app_id}: {why}", file=sys.stderr, flush=True)
        self.close_files()
        if self.window:
            self.window.destroy()
        self.gone(self)


class Installed(App):
    """An installed app that is being started or runs: its box too. When it has stopped by a fault, the notice
    that says so."""

    # Told to leave its screens; ended with its window kept.
    left = resting = False
    # What the app last said of its foreground services.
    claims = filming = hearing = sharing = False
    # Started without a window (at login); `away` until the person opens it.
    background = False

    def __init__(
        self,
        helper: "Helper",
        app: str,
        token: str,
        window: AppWindow | None = None,
        background: bool = False,
    ) -> None:
        """`window` is one that was kept when the app's process was ended. In the `background` the app gets
        no window to be seen."""
        self.helper, self.app = helper, app
        self.background = self.away = self.left = background
        self.busy_told = False
        # What a frozen app is told once it runs again: the latest of each kind, and buffers given back.
        self.later: dict[str, dict] = {}
        self.given_back: deque[dict] = deque(maxlen=GIVEN_BACK_AT_MOST)
        self.running: box.Running | None = None
        self.log: logs.Log | None = None
        self.names: names.Server | None = None
        self.children: children.Children | None = None
        self.networked = False
        # The folder of certificate authorities made for this start, and what the app was last told.
        self.authorities: Path | None = None
        self.told: dict = {}
        self.held = -1
        # The lock on what was made of Android's parts.
        self.using = -1
        self.pidfd = -1
        self.read = -1
        self.watches: list[int] = []
        self.timers: dict[str, int] = {}
        self.output = bytearray()
        self.shown = False
        self.failed = False
        self.closing = False
        # We have ended it, so how it ended says nothing.
        self.killed = False
        self.notice: life.Notice | None = None
        self.unanswering: life.Notice | None = None
        self.answering = life.Answering(self._ping, self._late, self._on_time, _after)
        # Those who asked for a start, or for its end, and wait to hear how it went.
        self.waiting: list[Callable[[dict], None]] = []
        self.stoppers: list[Callable[[dict], None]] = []
        # Starts that were asked for while it was closing: what starts it once it has gone, and whom to
        # answer if it is stopped instead.
        self.after: list[tuple[Callable[[], None], Callable[[dict], None]]] = []
        # What is to be handed over once the app shows something, and the types it says it can edit.
        self.to_open: list[incoming.Item] = []
        self.edits: list[str] = []
        # Started at login, rather than for a press.
        self.at_login = True
        # Presses on its notifications that wait for it, and notifications that wait for the person's yes.
        self.presses: list[dict] = []
        self.held_notes: dict[str, notifications.Note] = {}
        self.asking_to_notify = False
        # What the app has posted since it was last looked at, with the names of the channels.
        self.posted: dict[str, tuple[notifications.Note, str]] = {}
        self.player: mpris.Player | None = None
        # The latest said of the media session and its picture, until looked at.
        self.media_posted: Media | None = None
        self.media_picture: Media | None = None
        self.unseen_timer = 0
        # Alarms and jobs that wait for it; when one last rang; whether it was started for one; and whether
        # the person has stopped it, after which it sets none.
        self.events: deque[tuple[str, str]] = deque(maxlen=EVENTS_AT_MOST)
        self.rang = -math.inf
        self.planned = self.halted = False
        # Whether it may have alarms at their very time, as read at its start: not at every alarm it sets.
        self.exact = False
        library = helper.library
        sockets = helper.folder / "apps"
        sockets.mkdir(parents=True, exist_ok=True, mode=0o700)
        with library.locked():
            info = self.info = library.info(app)
            version = library.current(app)
            self.version = version
            self.version_name = life.clean(str(info.get("version_name", "")), 1)
            super().__init__(
                str(sockets / secrets.token_hex(8)),
                icons.name_of(app),
                info["label"],
                helper.theme,
                lambda _: None,
            )
            try:
                asked = permissions.asked_by(info)
                self.open_files(library.folder(app), info["label"], asked, helper.outgoing)
                self.open_sound(helper.sound)
                self.open_camera(helper.camera)
                self.camera.show(not background)
                self.open_screen(helper.camera)
                self.edits = list(info.get("edits", []))
                if window:
                    self.window = self._take_over(window, token)
                else:
                    self.window = self.open_window(token, unseen=background)
                icon = version / "icons/128.png"
                self.window.splash(str(icon) if icon.is_file() else None, info.get("splash", 0))
                self.held = library.hold(app)
                self.log = logs.Log(helper.logs, app)
                self._note("started")
                # By what was checked when it was installed, never by what the running app says.
                asked = INTERNET in info.get("permissions", ())
                self.networked = asked and helper.allows_network(app)
                self._start(version)
            except BaseException:
                self.end()
                raise
        self.timers["start"] = GLib.timeout_add_seconds(START_SECONDS, self._slow)

    def _take_over(self, window: AppWindow, token: str) -> AppWindow:
        window.adopt(self._send, self._shut, self._drop)
        self.drag = Drag(window, self.clipboard, self._tell)
        window.activate(token)
        return window

    def greeting(self) -> None:
        self.battery_changed()

    def start_words(self) -> dict:
        # Opened by the person before it was ready, it still hears that the computer has started.
        file = self.helper.library.folder(self.app) / "settings.json"
        self.exact = permissions.exact_alarms(self.info, settings.decided(file, "exact_alarms"))
        return {
            "boot": self.background and self.at_login,
            "background": self.background and self.away,
            "exact": self.exact,
        }

    # --- alarms and jobs (scheduler.py) ---

    def plan_said(self, message: Alarm | Job | JobDone | Unschedule) -> None:
        if self.halted:
            return
        self.helper.scheduler.request(self.app, message, self.exact)
        over = isinstance(message, JobDone) and not self.helper.scheduler.running(self.app)
        # An alarm has its own half minute, which the end of a job must not cut short.
        if over and time.monotonic() - self.rang > life_rules.DEFAULTS[life_rules.Power.MAINS].woken:
            self.helper.keeper.tell("work_done", self.app)

    def due(self, events: list[tuple[str, str]]) -> None:
        """Alarms to ring and jobs to start or stop; kept until the app is ready for them."""
        self.events.extend(events)
        if self.shown:
            self._deliver()

    def _deliver(self) -> None:
        events = list(self.events)
        self.events.clear()
        kinds = {kind for kind, _ in events}
        if "alarm" in kinds:
            self.rang = time.monotonic()
            self.helper.keeper.tell("woken", self.app, Wake.EVENT)
        if "job" in kinds:
            self.helper.keeper.tell("woken", self.app, Wake.JOB)
        for kind, token in events:
            self.push({"ev": kind, "token": token})

    # --- notifications ---

    def media_said(self, message: Media) -> None:
        """Looked at a few times a second at most, however often the app says it."""
        if self.closing:
            # Its player has gone, and must not come back for the app's last words.
            message.close()
            return
        self.media_posted = message
        if not message.same:
            if self.media_picture:
                self.media_picture.close()
            self.media_picture = message if message.size else None
        if "media" not in self.timers:
            self._look_at_media()
            self.timers["media"] = GLib.timeout_add(NOTES_MS, self._media_due)

    def _media_due(self) -> bool:
        if not self.media_posted:
            del self.timers["media"]
            return False
        self._look_at_media()
        return True

    def _look_at_media(self) -> None:
        message, self.media_posted = self.media_posted, None
        if not message:
            return
        if message.words is None:
            if self.player:
                self.player.show(None, None)
            return
        if not self.player:
            folder = self.helper.folder / "art"
            self.player = mpris.Player(
                self.app, self.title, folder, self.media_command, time.monotonic, _in_seconds
            )
        picture = None
        if held := self.media_picture:
            width, height = held.size
            pixels = os.pread(held.files[0], 4 * width * height, 0)
            if len(pixels) == 4 * width * height:
                picture = (width, height, pixels)
        self.player.show(mpris.State(**message.words), picture)

    def _no_player(self) -> None:
        self.media_posted = None
        if self.media_picture:
            self.media_picture.close()
            self.media_picture = None
        if self.player:
            self.player.close()
            self.player = None

    def media_command(self, what: str, position: int) -> None:
        """A media key, or a button of the desktop's player: the person's press."""
        if self.closing or self.resting or self.failed:
            return
        self.helper.keeper.tell("woken", self.app, Wake.PRESSED)
        if what == "raise":
            self.come_back("")
        else:
            self.push({"ev": "media_key", "key": what, "position": position})

    def notified(self, message: Notify) -> None:
        words = dict(message.words)
        picture = None
        if message.size:
            width, height = message.size
            pixels = os.pread(message.files[0], 4 * width * height, 0)
            if len(pixels) == 4 * width * height:
                picture = (width, height, pixels)
        message.close()
        buttons = tuple(notifications.Button(**one) for one in words.pop("buttons"))
        note = notifications.Note(**words, buttons=buttons, picture=picture)
        if message.key in self.posted or len(self.posted) < 2 * notifications.OPEN_AT_MOST:
            name = life.clean(message.channel_name, 1)[: notifications.LABEL_AT_MOST]
            self.posted[message.key] = note, name
        if "notes" not in self.timers:
            self._look_at_posted()
            self.timers["notes"] = GLib.timeout_add(NOTES_MS, self._notes_due)

    def _notes_due(self) -> bool:
        # No timer where nothing has come since.
        if not self.posted:
            del self.timers["notes"]
            return False
        self._look_at_posted()
        return True

    def _look_at_posted(self) -> None:
        """Each look reads the app's settings, so an app that never stops posting gets a few a second."""
        posted, self.posted = self.posted, {}
        if not posted:
            return
        try:
            named = {note.channel: name for note, name in posted.values() if note.channel}
            settings.note_channels(self.kept, named)
            may = self.helper.may_notify(self.app)
            channels = settings.channels(self.kept)
            for key, (note, _) in posted.items():
                if may:
                    self._post(key, note, channels)
                else:
                    self._ask_to_notify(key, note)
        except Problem as problem:
            print(f"kite-droidd: {self.app}: {problem}", file=sys.stderr, flush=True)
        self.tell_unseen()

    def _post(self, key: str, note: notifications.Note, channels: dict[str, dict]) -> None:
        if channels.get(note.channel, {}).get("off"):
            self.helper.notes.cancel(self.app, key)
        else:
            self.helper.notes.post(self.app, self.title, key, note)

    def _ask_to_notify(self, key: str, note: notifications.Note) -> None:
        """Asked at the first notification, of an app that has or is getting a window, and not again after a
        no. Nothing is shown before the yes."""
        undecided = settings.decided(self.kept, "notifications") is None
        if (
            not undecided
            or settings.refused_once(self.kept, "notifications")
            or not permissions.wanted("notifications", self.asked)
            or self.away
            or not self.permissions
        ):
            return
        if key in self.held_notes or len(self.held_notes) < notifications.OPEN_AT_MOST:
            self.held_notes[key] = note
        if not self.asking_to_notify:
            self.asking_to_notify = True
            self.permissions.request(("notifications",), self._may_now)

    def _may_now(self, *_: object) -> None:
        self.asking_to_notify = False
        held, self.held_notes = self.held_notes, {}
        if self.helper.may_notify(self.app):
            channels = settings.channels(self.kept)
            for key, note in held.items():
                self._post(key, note, channels)

    def press(self, words: dict, screen: bool, token: str) -> None:
        """The person pressed a notification of this app's. `screen`: what it means opens one."""
        if self.resting:
            self.helper.wake_resting(self, token)
            self.helper.apps[self.app].press(words, screen, token)
        elif not self.shown:
            self.presses.append(words)
            if screen:
                # It may be starting without a window.
                self.come_back(token)
        else:
            self.helper.keeper.tell("woken", self.app, Wake.PRESSED)
            if screen:
                self.come_back(token)
            self._pressed_in_app(words)

    def _pressed_in_app(self, words: dict) -> None:
        # The person's press: good for one thing to be opened outside.
        if self.files:
            self.outward.pressed()
        self.push({"ev": "clicked", **words})

    def films(self, on: bool) -> None:
        self.filming = on
        self._tell_recording()

    def hears(self, on: bool) -> None:
        self.hearing = on
        self._tell_recording()

    def shares(self, on: bool) -> None:
        self.sharing = on
        self._tell_recording()

    def _tell_recording(self) -> None:
        on = self.filming or self.hearing or self.sharing
        self.helper.keeper.tell("recording", self.app, on)

    def reviewed(self) -> None:
        try:
            word = settings.decided(self.kept, autostart.NAME)
        except Problem:
            word = False
        self.helper.review_notes(self.app)
        if word is not None:
            self.helper.drop_question(self.app)
        self.helper.keeper.tell("allow", self.app, word is True)

    def battery_changed(self) -> None:
        if self.welcomed and self.connection and self.helper.battery:
            self.push({"ev": "battery", **self.helper.battery})

    def to_be_fresh(self) -> bool:
        mark = self.helper.library.folder(self.app) / STOPPED
        stopped = mark.exists()
        mark.unlink(missing_ok=True)
        return stopped

    def _start(self, version: Path) -> None:
        # Looked for at each start: an update may have come. A running app keeps what it began with.
        parts = self.helper.find_parts()
        self.using = setup.hold(parts)
        more = {}
        if self.networked:
            self.told = self.helper.connection_state()
            more["network"] = True
            more["settings"] = {"KD_NETWORK": json.dumps(self.told)}
            self.authorities = self.helper.authorities(parts)
            more["certificates"] = self.authorities
        if self.shared:
            kinds = ",".join(one.place + (":w" if one.write else "") for one in self.shared)
            more.setdefault("settings", {})["KD_SHARED"] = kinds
        # What Android's side is told it holds (services/Grants.java). The desktop's doors ask for themselves.
        said = more.setdefault("settings", {})
        said["KD_CAMERA"] = ",".join(camera.kinds())
        said["KD_INSTALL"] = ",".join(permissions.INSTALLED)
        said["KD_ALLOWED"] = ",".join(name for name in permissions.DEVICES if name in self.had)
        said["KD_AGAIN"] = ",".join(
            name if name in permissions.DEVICES else media.KINDS[name].androids
            for name in permissions.ASKED_FOR
            if settings.refused_once(self.kept, name)
        )
        description = box.Box(
            self.app,
            shared={one.place: (Path(one.path), one.write) for one in self.folders_in_box},
            system=parts.system,
            apex=parts.apex,
            prepared=parts.prepared,
            jar=parts.jar,
            libraries=parts.libraries,
            web=parts.web,
            package=package_files(version),
            data=self.helper.library.folder(self.app) / "data",
            link=Path(self.path),
            **self.helper.drawing,
            **more,
        )
        self.children = children.Children(
            # Its words are for the log alone: that it crashed says nothing of how the app ends.
            description,
            self._keep,
            self._keep_datagram,
            self.helper.change,
        )
        command = [*box.RUNTIME, "org.kitedroid.Main", "--app", description.package_folder]
        self.read, write = os.pipe()
        os.set_blocking(self.read, False)
        try:
            self.running = box.start(
                description, command, change=self.helper.change, stdout=write, stderr=write
            )
        except BaseException:
            # What bubblewrap itself said of it.
            os.close(write)
            write = -1
            self._take_output()
            raise
        finally:
            if write >= 0:
                os.close(write)
        if self.running.names:
            self.names = names.Server(self.running.names)
        self._watch(self.read, self._printed)
        self.running.log.setblocking(False)
        self._watch(self.running.log.fileno(), self._logged)
        self.pidfd = os.pidfd_open(self.running.process.pid)
        self._watch(self.pidfd, self._exited, GLib.PRIORITY_DEFAULT)

    def _watch(self, fd: int, then: Callable, priority: int = READ_LAST) -> None:
        when = GLib.IOCondition.IN | GLib.IOCondition.HUP
        self.watches.append(GLib.unix_fd_add_full(priority, fd, when, then))

    # --- the log ---

    def _keep(self, data: bytes) -> None:
        if not self.log:
            return
        self.log.write(data)
        if self.log.waiting and "log" not in self.timers:
            self.timers["log"] = GLib.timeout_add_seconds(LOG_SECONDS, self._written)

    def _written(self) -> bool:
        del self.timers["log"]
        self.log.flush()
        return False

    def _note(self, what: str) -> None:
        when = time.strftime("%Y-%m-%d %H:%M:%S")
        self._keep(f"=== {when} {self.title} {self.version_name}: {what} ===\n".encode())

    def _take_printed(self, piece: bytes) -> None:
        self.output = (self.output + piece)[-TAIL:]
        self._keep(piece)

    def _take_output(self) -> None:
        """All that is there of what was printed."""
        with contextlib.suppress(OSError):
            # An app that prints without end is not waited for.
            for _ in range(64):
                if not (piece := os.read(self.read, 65536)):
                    break
                self._take_printed(piece)

    def _printed(self, fd: int, _: object) -> bool:
        try:
            piece = os.read(fd, 65536)
        except BlockingIOError:
            return True
        self._take_printed(piece)
        return bool(piece)

    def _logged(self, *_: object) -> bool:
        """One message of Android's log; it stops when nobody takes them."""
        try:
            message = self.running.log.recv(logd.LARGEST_MESSAGE)
        except BlockingIOError:
            return True
        except OSError:
            return False
        self._keep_datagram(message)
        return bool(message)

    def _keep_datagram(self, message: bytes) -> None:
        entry = logd.parse(message)
        if entry and logd.at_least(entry.level, "I"):
            self._keep(entry.lines().encode(errors="replace"))

    def child(self, number: int) -> None:
        try:
            if not self.children:
                raise Problem("the app is ending")
            end = self.children.start()
        except (Problem, OSError) as problem:
            self._note(f"no second process: {problem}")
            self.push({"id": number, "ok": False, "why": str(problem)})
            return
        self.push({"id": number, "ok": True, "file": True}, end)

    def _settings_window(self) -> bool:
        self.helper.show_settings(self.app)
        return True

    def restart(self) -> Callable[[], None] | None:
        def again() -> None:
            if self.closing or not self.connection:
                return
            run = {"do": "run", "app": self.app}
            # First: one that rests and has saved is gone as soon as it is closed.
            self.after.append((lambda: self.helper.take(run, lambda _: None), lambda _: None))
            self.close()

        return again

    # --- the start ---

    def ask(self, answer: Callable[[dict], None]) -> None:
        """`answer` hears how the start went, at once where that is known."""
        if self.shown:
            answer({"ok": True})
        else:
            self.waiting.append(answer)

    def _answer(self, said: dict) -> None:
        waiting, self.waiting = self.waiting, []
        for answer in waiting:
            answer(said)

    def drawn(self) -> None:
        if self.shown:
            if self.window:
                self.window.uncover()
            if self.background:
                # Its first picture after a start without a window: this version starts.
                self.background = False
                self.helper.library.started(self.app, self.version)
            return
        # Nobody asked to see it.
        if self.background and self.away:
            return
        self.shown = True
        self._cancel("start")
        self.reviewed()
        self.helper.keeper.tell("shown", self.app)
        if self.claims:
            self.helper.keeper.tell("claims", self.app, True)
        if not self.window.visible_now():
            self.helper.keeper.tell("hidden", self.app)
        self.window.uncover()
        self.helper.library.started(self.app, self.version)
        self._started()

    def ready(self) -> None:
        """A start without a window has got as far as it goes."""
        if self.shown or not self.background:
            return
        self.shown = True
        self._cancel("start")
        self.reviewed()
        if self.away:
            # Runs by the rules of something that has come for it: ended when it has nothing to go on for.
            wake = Wake.PRESSED if self.presses else Wake.EVENT
            self.helper.keeper.tell("woken", self.app, wake)
        else:
            # The person has opened it while it was starting.
            self.helper.keeper.tell("shown", self.app)
            self._come_in()
        if self.claims:
            self.helper.keeper.tell("claims", self.app, True)
        self._started()

    def _started(self) -> None:
        self._answer({"ok": True})
        if self.networked:
            self.connection_changed(self.helper.connection_state())
        presses, self.presses = self.presses, []
        for words in presses:
            self.helper.keeper.tell("woken", self.app, Wake.PRESSED)
            self._pressed_in_app(words)
        self._deliver()
        waiting, self.to_open = self.to_open, []
        for item in waiting:
            self.hand_over(item)

    def targets(self, shared: Shared) -> list[tuple[str, str]]:
        mimes = [mime for _, mime in shared.files] or ["text/plain"]
        kind = "sends_many" if len(shared.files) > 1 else "sends"
        found = []
        for app in self.helper.library.installed():
            info = self.helper.library.info(app)
            if app != self.app and incoming.takes(info.get(kind, []), mimes):
                found.append((app, life.clean(str(info.get("label", app)), 1)))
        return sorted(found, key=lambda one: one[1].casefold())

    def deliver_to(self, app: str, item: incoming.Item) -> None:
        def answer(said: dict) -> None:
            if not said.get("ok"):
                print(f"kite-droidd: {app} did not take it: {said.get('why')}", file=sys.stderr, flush=True)

        try:
            self.helper.run(app, "", answer, item)
        except Problem as problem:
            answer({"why": str(problem)})

    def hand_over(self, item: incoming.Item) -> None:
        """A link, files or text for the app: once it shows something, so that they lie on top of it."""
        if not self.shown:
            self.to_open.append(item)
        elif item.uri:
            self._tell_of({"ev": "open", "uri": item.uri})
        else:

            def job() -> list[dict]:
                found = []
                for path in item.paths:
                    write = not item.send and incoming.takes(self.edits, [incoming.mime_of(path)])
                    if about := self.files.offer(path, write, item.ours):
                        found.append(about)
                    else:
                        print(f"kite-droidd: a file was not given to {self.app}", file=sys.stderr, flush=True)
                return found

            def done(found: list[dict]) -> None:
                if found or item.text:
                    extra = {"send": True, "text": item.text, "subject": item.subject} if item.send else {}
                    self._tell_of({"ev": "open", "files": found, **extra})

            self.files.run(job, done)

    def _tell_of(self, event: dict) -> None:
        if not self.closing:
            self.push(event)

    def _slow(self) -> bool:
        del self.timers["start"]
        if self.background and self.away:
            # Nobody waits to see it, and nobody could end it.
            self._note("ended: it did not get ready without a window")
            self._answer({"ok": False, "why": f"{self.title} did not get ready."})
            self.helper.forget(self)
            return False
        self._answer({"ok": False, "why": f"{self.title} has not shown anything yet; it is still starting."})
        return False

    def _cancel(self, name: str) -> None:
        if timer := self.timers.pop(name, 0):
            GLib.source_remove(timer)

    # --- what the app says, and what it is told ---

    def _take(self, message: Message) -> None:
        if not self.greeted and not isinstance(message, Hello):
            raise BadMessage("something before hello")
        # Nobody sees it any more; it has only to save and go.
        if (
            self.closing
            and not isinstance(message, (Saved, ForegroundService, *PLANS))
            and not (isinstance(message, FileRequest) and message.do != "pick")
        ):
            message.close()
        elif isinstance(message, PLANS):
            self.plan_said(message)
        elif isinstance(message, ForegroundService):
            self.claims, self.mic_claim = message.on, message.microphone
            self._screen_service(message.screen)
            self.senses()
            if self.shown:
                self.helper.keeper.tell("claims", self.app, message.on)
            self.tell_unseen()
        elif isinstance(message, NoScreens):
            if self.shown and not self.away and not self.closing:
                self.put_away()
        elif isinstance(message, Ready):
            self.ready()
        elif isinstance(message, Notify):
            self.notified(message)
        elif isinstance(message, Media):
            self.media_said(message)
        elif isinstance(message, Unnotify):
            self.held_notes.pop(message.key, None)
            self.posted.pop(message.key, None)
            if message.key:
                self.helper.notes.cancel(self.app, message.key)
            else:
                self.held_notes.clear()
                self.posted.clear()
                self.helper.notes.cancel_all(self.app, lambda note: not note.ours)
            self.tell_unseen()
        elif isinstance(message, Saved):
            self.helper.keeper.tell("saved", self.app, message.n)
        elif isinstance(message, Pong):
            self.answering.answered(message.n)
        elif self.away and isinstance(message, PermitRequest):
            # An app whose window is closed puts no other before the person.
            allowed, again = self.permissions.holds(message.what) if self.permissions else ([], [])
            self._reply({"id": message.id, "ok": True, "allowed": allowed, "again": again}, None)
        elif self.away and isinstance(message, FileRequest) and message.do == "pick":
            message.close()
            self._reply({"id": message.id, "ok": False, "why": "its window is closed", "errno": 0}, None)
        else:
            super()._take(message)

    def _send(self, message: dict) -> None:
        """What the window says."""
        kind = message.get("ev")
        if kind == "configure" and self.resting:
            if message["visible"]:
                try:
                    self.helper.wake_resting(self)
                except (Problem, OSError) as problem:
                    print(f"kite-droidd: {self.app} cannot be started again: {problem}", file=sys.stderr)
            return
        if kind == "configure" and self.shown and not self.away and not self.closing:
            self.helper.keeper.tell("shown" if message["visible"] else "hidden", self.app)
            if message["visible"]:
                self._come_in()
        super()._send(message)
        if not (self.shown and self.welcomed and self.connection):
            return
        if kind == "configure" and not message["visible"]:
            # A window out of sight gets no input and may rest as long as it likes.
            self.answering.quiet()
        elif kind in ("key", "text", "back", "scroll") or (kind == "touch" and message["action"] in TOUCHES):
            self.answering.input()

    def connection_changed(self, state: dict) -> None:
        """Tells the app how the network is, where that is new to it."""
        if self.networked and self.welcomed and self.connection and state != self.told:
            self.told = state
            self.push({"ev": "network", **state})

    def push(self, message: dict, carried: socket.socket | Descriptor | None = None) -> None:
        """A frozen app reads nothing: what only says how things are waits, and what somebody waits for
        wakes it first."""
        if self.frozen and self.connection:
            kind = message.get("ev")
            if kind in ("configure", "network", "media", "frame", "battery"):
                self.later[kind] = message
                return
            if kind == "released":
                self.given_back.append(message)
                return
            self.helper.keeper.tell("woken", self.app, Wake.EVENT)
        super().push(message, carried)

    def note_busy(self) -> None:
        busy = bool(self.unanswered)
        if self.shown and not self.closing and busy != self.busy_told:
            self.busy_told = busy
            self.helper.keeper.tell("busy", self.app, busy)

    # --- what the rules want of it ---

    def carry(self, change: Change) -> None:
        if change.now is State.ENDED:
            if self.window and not self.away and not self.closing and change.why is Why.MEMORY:
                self.rest()
            else:
                self.helper.forget(self)
        elif change.now is State.FROZEN:
            self.freeze()
        else:
            self.thaw()
            if change.now is State.SAVING:
                self.left = True
                self.push({"ev": "save", "n": change.ask})
        if change.why is Why.CLAIM_SPENT and change.now is State.SAVING:
            # Without an answer it goes on to rest.
            self.helper.ask_background(self.app)

    def freeze(self) -> None:
        if self.running:
            self.answering.quiet()
            self.frozen = True
            self.senses()
            self.running.freeze()
            for child in self.children.running if self.children else []:
                child.running.freeze()

    def thaw(self) -> None:
        if not self.frozen:
            return
        self.frozen = False
        self.senses()
        self.running.thaw()
        for child in self.children.running if self.children else []:
            child.running.thaw()
        waiting = [*self.given_back, *self.later.values()]
        self.given_back.clear()
        self.later.clear()
        for message in waiting:
            self.push(message)

    def _come_in(self) -> None:
        """Its window is there to be seen: the screens it left go on."""
        if self.left and not self.frozen:
            self.left = False
            self.push({"ev": "show"})

    def come_back(self, token: str) -> None:
        """The person starts an app that runs."""
        if self.resting:
            self.helper.wake_resting(self, token)
            return
        closed, self.away = self.away, False
        self.senses()
        self.tell_unseen()
        self.window.activate(token)
        if closed and self.shown:
            self.helper.keeper.tell("shown", self.app)
            self._come_in()

    def tell_unseen(self) -> None:
        """An app that goes on with nothing of it on the screen is said to, with a button to stop it; not in
        the moments after its window closed, when it may only be finishing (docs/life.md)."""
        notes = self.helper.notes
        unseen = self.claims and self.away and not (self.closing or self.resting)
        if not unseen or notes.has_service(self.app):
            if self.unseen_timer:
                GLib.source_remove(self.unseen_timer)
                self.unseen_timer = 0
            notes.cancel(self.app, notifications.OURS)
        elif not self.unseen_timer:
            grace = life_rules.DEFAULTS[life_rules.Power.MAINS].closed
            self.unseen_timer = GLib.timeout_add(int(1000 * grace), self._say_unseen)

    def _say_unseen(self) -> bool:
        self.unseen_timer = 0
        if not self.claims or not self.away or self.closing:
            return False
        note = notifications.Note(
            "Running in the background",
            "Nothing of it is on the screen.",
            quiet=True,
            service=True,
            buttons=(notifications.Button("Stop"),),
            ours=True,
        )
        self.helper.notes.post(self.app, self.title, notifications.OURS, note)
        return False

    def put_away(self) -> None:
        """The person closed the window: the app keeps what it has and rests (docs/life.md)."""
        self.away = True
        self.senses()
        self.outward.forget_press()
        self.answering.quiet()
        if self.files:
            self.files.withdraw()
        if self.permissions:
            self.permissions.dismiss()
        if self.screen:
            self.screen.unseen()
        if self.sharing:
            self.sharing.close()
        if not self.frozen:
            self.left = True
            self.push({"ev": "close"})
        self.window.hide()
        self.helper.keeper.tell("closed", self.app)
        self.tell_unseen()

    def rest(self) -> None:
        """Ends the process, which has saved; the window stays and starts the app when it is looked at."""
        self.resting = True
        window, self.window = self.window, None
        self._release()
        self.window = window

    def _ping(self, number: int) -> None:
        super()._send({"ev": "ping", "n": number})

    def _late(self) -> None:
        if self.unanswering or self.closing or not self.window:
            return
        self.unanswering = life.Notice(
            self.app_id,
            f"{self.title} isn't responding",
            "",
            [("Wait", self._wait), ("Close", self._give_up)],
            self._wait,
        )

    def _on_time(self) -> None:
        if self.unanswering:
            self.unanswering.destroy()
            self.unanswering = None

    def _wait(self) -> None:
        self._on_time()
        self.answering.wait()

    def _give_up(self) -> None:
        self._note("closed because it did not respond")
        self.helper.forget(self)

    # --- the end ---

    def end_soon(self) -> None:
        if "withdrawn" not in self.timers:
            self.timers["withdrawn"] = GLib.timeout_add_seconds(WITHDRAWN_SECONDS, self._ended_for_that)

    def _ended_for_that(self) -> bool:
        del self.timers["withdrawn"]
        self._note("ended: a permission was taken back")
        if not self.shown or not self.connection:
            self._answer({"ok": False, "why": f"A permission of {self.title} was taken back."})
            self.helper.forget(self)
        else:
            self.closing = self.killed = True
            self.answering.quiet()
            self._drop_window()
            self.running.kill()
        return False

    def _shut(self) -> None:
        """The person closed the window."""
        if self.resting:
            self.helper.forget(self)
        elif not self.shown or not self.connection:
            self._answer({"ok": False, "why": f"{self.title} was closed before it had started."})
            self.helper.forget(self)
        elif not self.closing:
            self.put_away()

    def close(self) -> None:
        """Ends the app for good: the window goes at once, and it has a few seconds to save."""
        if self.closing:
            return
        self.closing = True
        self.answering.quiet()
        if self.files:
            self.files.withdraw()
        if self.permissions:
            self.permissions.close()
        self._drop_window()
        self.helper.keeper.tell("stop", self.app)

    def stop(self, now: bool, answer: Callable[[dict], None]) -> None:
        """`answer` hears when nothing of the app is left."""
        self.halted = True
        self.posted.clear()
        self._no_player()
        if self.resting:
            self.stoppers.append(answer)
            self.helper.forget(self)
            return
        self.stoppers.append(answer)
        # A start that waits for the end of it is off: it is to stop.
        after, self.after = self.after, []
        for _, refuse in after:
            refuse({"ok": False, "why": f"{self.title} was stopped."})
        if now or self.failed or not (self.shown and self.connection):
            self.helper.forget(self)
        else:
            self.close()

    def _closed(self, why: str) -> None:
        print(f"kite-droidd: {self.app}: {why}", file=sys.stderr, flush=True)
        self.connection = None
        if self.closing:
            return
        # Nobody is left to hear what the person chooses.
        self.close_files()
        self._note(f"the link to it was closed: {life.clean(why, 1)}")
        if not self.shown:
            # The box's end says what happened; make sure that it comes.
            self.running.kill()
            return
        self.answering.quiet()
        self._drop_window()
        self.timers["end"] = GLib.timeout_add_seconds(END_SECONDS, self._kill)

    def _drop_window(self) -> None:
        if self.window:
            self.window.destroy()
            self.window = None

    def _kill(self) -> bool:
        del self.timers["end"]
        self.killed = True
        self.running.kill()
        return False

    def _exited(self, *_: object) -> bool:
        code = self.running.process.wait()
        # What it printed last may still be on its way.
        self._take_output()
        said = life.report(bytes(self.output))
        # What an app that ended well has printed before, a mark of ours among it, is not a crash.
        faulty = code != 0 and (said is not None or not self.killed)
        if self.closing or (self.shown and not faulty):
            self.helper.forget(self)
        elif self.away:
            # The person has closed it and waits for nothing: the log says it.
            self._note(f"stopped with code {code} while no window of it was open")
            self.helper.forget(self)
        else:
            self._tell(code, said)
        return False

    def _tell(self, code: int, said: str | None) -> None:
        """Lets go of the box and tells the person, who alone can start it again."""
        if self.shown:
            headline, why = f"{self.title} stopped", ""
        else:
            headline = f"{self.title} did not start"
            why = ""
            if (self.helper.library.folder(self.app) / "previous").is_symlink():
                why = "The version before it is still kept, and its data is as it is."
        details = f"{self.title} {self.version_name}, ended with code {code}\n\n"
        details += said or life.clean(bytes(self.output).decode(errors="replace"))
        self._note(f"stopped with code {code}")
        sentence = f"{headline} (it ended with code {code}). {why}".strip()
        print(f"kite-droidd: {self.app}: {sentence}", file=sys.stderr, flush=True)
        self._release()
        self._drop_window()
        self.failed = True
        # Only the notice is left, which no rule may take away.
        self.helper.keeper.tell("gone", self.app)
        self.notice = life.Notice(
            self.app_id,
            headline,
            why,
            [("Open again", self._again)],
            lambda: self.helper.forget(self),
            details,
        )
        self._answer({"ok": False, "why": sentence})

    def _again(self) -> None:
        self.helper.take({"do": "run", "app": self.app}, lambda _: None)

    def _release(self) -> None:
        """Lets go of the box and all that belongs to it. Safe to call twice."""
        if not self.closing:
            # An app may post and end at once.
            self._look_at_posted()
        # A service's notification goes with its service; the others stay, as on Android.
        self._no_player()
        self.claims = self.mic_claim = self.screen_claim = False
        if self.screen:
            self.screen.stop()
        self.tell_unseen()
        self.helper.notes.cancel_all(self.app, lambda note: note.service)
        self.held_notes.clear()
        for watch in self.watches:
            # A watch that gave up by itself is gone already.
            if GLib.main_context_default().find_source_by_id(watch):
                GLib.source_remove(watch)
        self.watches.clear()
        self.answering.quiet()
        self.close_files()
        self.later.clear()
        self.given_back.clear()
        self.unanswered.clear()
        self.carrying.clear()
        if self.names:
            self.names.close()
            self.names = None
        if self.children:
            self.children.close()
            self.children = None
        self._stop_listening()
        if self.connection:
            connection, self.connection = self.connection, None
            connection.closed = lambda _: None
            connection.close("ended")
        if self.running:
            # A job that ran in it is tried again. Not for one that rested: its process went then.
            self.helper.scheduler.ended(self.app)
            # Frozen or not, it ends; `thaw` lets go of what held it.
            self.running.kill()
            self.running.process.wait()
            self.running.thaw()
            self.frozen = False
            self._take_output()
            self.running.close()
            self.running = None
        if self.read >= 0:
            os.close(self.read)
            self.read = -1
        for name in list(self.timers):
            self._cancel(name)
        if self.log:
            self.log.close()
            self.log = None
        if self.pidfd >= 0:
            os.close(self.pidfd)
            self.pidfd = -1
        if self.held >= 0:
            os.close(self.held)
            self.held = -1
        if self.using >= 0:
            os.close(self.using)
            self.using = -1
        if self.authorities:
            shutil.rmtree(self.authorities, ignore_errors=True)
            self.authorities = None

    def end(self) -> None:
        """Ends the app, whatever state it is in, and takes its windows away."""
        self._release()
        for notice in self.notices:
            notice.destroy()
        self.notices.clear()
        self._drop_window()
        if self.notice:
            self.notice.destroy()
            self.notice = None
        self._answer({"ok": False, "why": f"{self.title} was ended."})
        stoppers, self.stoppers = self.stoppers, []
        for answer in stoppers:
            answer({"ok": True})


def _desktop(libraries: Path) -> dict:
    """What a box needs of the desktop's libraries: to draw with this computer's graphics chip, and to play
    sound. Nothing where they are missing: Android then draws on the processor and plays no sound."""
    found = hostlibs.find()
    if hostlibs.problem(found):
        return {}
    files = {place: file for place, file in found.files.items() if ":" not in str(file)}
    bridge = libraries.parent / "bridge"
    if (bridge / "kd_host").is_file():
        files["kd_host"] = bridge / "kd_host"
    if (bridge / "libkd_sound.so").is_file():
        files["lib/libkd_sound.so"] = bridge / "libkd_sound.so"
    if (bridge / "libkd_media.so").is_file():
        files["lib/libkd_media.so"] = bridge / "libkd_media.so"
    chip = box.Chip.find(RENDER_NODE) if os.access(RENDER_NODE, os.R_OK | os.W_OK) else None
    return {"desktop": files, "chip": chip}


class Helper:
    """The apps that run, and the socket that `kite-droid` talks on."""

    def __init__(
        self,
        folder: Path,
        library: Library,
        find_parts: Callable[[], Parts],
        listening: socket.socket,
        loop: GLib.MainLoop,
        change: Callable,
        drawing: dict,
        log_folder: Path,
        settings_file: Path,
        sound: Path,
        camera: Path,
    ) -> None:
        self.folder, self.library, self.find_parts, self.loop = folder, library, find_parts, loop
        self.change, self.drawing, self.logs = change, drawing, log_folder
        # The desktop's side of sound, which the door loads and the app plays through.
        self.sound = sound
        self.camera = camera
        # Made for the first app with a network.
        self.settings_file = settings_file
        self.monitor: connectivity.Monitor | None = None
        self.rules = ""
        self.theme = Theme()
        self.apps: dict[str, Installed] = {}
        self.keeper = keeper.Keeper(self._carry)
        self.battery: dict = {}
        # Both are told of the world before there is a plan to tell.
        self.scheduler: scheduler.Scheduler | None = None
        self.idle_watch: pressure.Idle | None = None
        self.supply = pressure.Supply(self._power, self._battery)
        self.memory = pressure.Pressure(lambda: self.keeper.tell("memory_short"))
        # Set while the helper is ending: what is called once no app is left.
        self.ended: Callable[[], None] | None = None
        # The settings windows by their apps, and the apps of which something is being deleted.
        self.windows: dict[str, app_settings.AppSettings] = {}
        self.busy: set[str] = set()
        # The questions about running in the background that are open, by app.
        self.questions: dict[str, life.Notice] = {}
        self.notes = notifications.Notes(
            notifications.Desktop, self.pressed_note, time.monotonic, _in_seconds, self._notes_changed
        )
        # The apps' entries in the desktop's menu, beside their folder.
        self.menu = Menu(library.apps.parent.parent)
        self.idle = 0
        self.outgoing = log_folder.parent / "outgoing"
        opening.Copies(self.outgoing).sweep()
        self.listening = listening
        GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, listening.fileno(), GLib.IOCondition.IN, self._accept)
        self.scheduler = scheduler.Scheduler(library, self, wakeup.Wakeup(wakeup.units(settings_file.parent)))
        self.scheduler.flush()
        self._rest()

    def _rest(self) -> None:
        """Starts the count towards the end where nothing runs, and stops it where something does."""
        # A notification that is there must do something when it is pressed.
        needed = bool(self.apps or self.windows or self.busy or self.questions or self.notes.any())
        needed = needed or bool(self.scheduler and self.scheduler.needed())
        if self.idle and needed:
            GLib.source_remove(self.idle)
            self.idle = 0
        elif not needed and not self.idle:
            self.idle = GLib.timeout_add_seconds(IDLE_SECONDS, lambda: self.loop.quit() or False)

    def allows_network(self, app: str) -> bool:
        """Has the person left it on, for all apps and for this one, and can a network be made at all?"""
        files = (self.settings_file, self.library.folder(app) / "settings.json")
        if not all(settings.load(file)["network"] for file in files):
            return False
        if missing := network.missing():
            print(f"kite-droidd: no network for apps: {missing}", file=sys.stderr)
            return False
        return True

    def connection_state(self) -> dict:
        if not self.monitor:
            self.monitor = connectivity.Monitor(self._network_changed)
            self.rules = network.current_rules()
        return self.monitor.state().as_dict()

    def _network_changed(self) -> None:
        self._world_changed()
        running = [app for app in self.apps.values() if app.networked and app.running]
        try:
            rules, state = network.current_rules(), self.monitor.state().as_dict()
        except OSError as error:
            print(f"kite-droidd: apps lose their network: {error}", file=sys.stderr, flush=True)
            for app in running:
                app.running.cut()
            return
        if rules != self.rules:
            # An address of the computer's has come or gone: no app may reach the new one.
            self.rules = rules
            for app in running:
                app.running.restrict(rules)
        for app in running:
            app.connection_changed(state)

    def authorities(self, parts: Parts) -> Path | None:
        """The certificate authorities for one app, where the person wants the computer's own trusted too."""
        if not settings.load(self.settings_file)["certificates"]:
            return None
        parent = self.folder / "certificates"
        parent.mkdir(exist_ok=True, mode=0o700)
        return certificates.merged(parts.apex, parent / secrets.token_hex(8))

    def _battery(self, level: int, charging: bool) -> None:
        self.battery = {"level": level, "charging": charging}
        for app in list(self.apps.values()):
            app.battery_changed()

    def _carry(self, change: Change) -> None:
        # Who is on the screen is part of when apps may be woken.
        self._world_changed()
        if app := self.apps.get(change.app):
            app.carry(change)

    # --- alarms and jobs ---

    def ending(self) -> bool:
        return self.ended is not None

    def world(self) -> schedule.World:
        """What jobs may ask for. The network and the person's being away are watched only once asked."""
        plan = self.scheduler.plan if self.scheduler else None
        network = self.connection_state() if plan and plan.wants("network") else {}
        if plan and plan.wants("idle") and not self.idle_watch:
            self.idle_watch = pressure.Idle(self._world_changed)
        shown = (app for app in self.apps if self.keeper.rules.state(app) is State.SHOWN)
        return schedule.World(
            connected=network.get("connected", True),
            metered=network.get("metered", False),
            on_battery=self.supply.on_battery,
            saving=self.supply.told is life_rules.Power.SAVING,
            idle=bool(self.idle_watch and self.idle_watch.idle),
            shown=frozenset(shown),
        )

    def _world_changed(self) -> None:
        if self.scheduler and self.scheduler.plan.apps():
            self.scheduler.changed()

    def _power(self, power: life_rules.Power) -> None:
        self.keeper.tell("power", power)
        self._world_changed()

    def scheduled_changed(self) -> None:
        self._rest()

    def deliver(self, name: str, due: schedule.Due) -> None:
        """Hands an app what has come due, starting it without a window where it does not run."""
        events = [
            (kind, token)
            for kind, found in (("job_stop", due.stop), ("alarm", due.ring), ("job", due.start))
            for app, token in found
            if app == name
        ]
        folder = self.library.folder(name)
        if name in self.busy:
            # An update takes a moment, and must not cost a reminder.
            GLib.timeout_add_seconds(BUSY_SECONDS, lambda: self.deliver(name, due) or False)
            return
        if self.ending() or name not in self.library.installed() or (folder / STOPPED).exists():
            return
        app = self.apps.get(name)
        if app and app.closing:
            app.after.append((lambda: self.deliver(name, due), lambda _: None))
            return
        if app and app.resting:
            self.wake_resting(app)
            app = self.apps.get(name)
        if not app:
            if all(kind == "job_stop" for kind, _ in events) and name not in due.warm:
                return
            app = self.apps[name] = Installed(self, name, "", background=True)
            app.planned, app.at_login = True, False
        app.due(events)

    def wake_resting(self, app: Installed, token: str = "") -> None:
        """Starts the app again in the window that was kept. The window goes where that fails."""
        window, app.window = app.window, None
        if app.drag:
            app.drag.close()
        if self.apps.get(app.app) is app:
            del self.apps[app.app]
        app.end()
        try:
            self.apps[app.app] = Installed(self, app.app, token, window)
        except (Problem, OSError):
            window.destroy()
            self.keeper.tell("gone", app.app)
            self._rest()
            raise

    def stop_all(self, then: Callable[[], None]) -> None:
        """The person logs out: every app has its time to save, all at once."""
        self.ended = then
        self._drop_questions()
        self.notes.close_all()
        for app in list(self.apps.values()):
            if app.resting or not (app.shown and app.connection):
                self.forget(app)
            else:
                app.close()
        self._ending()

    def _ending(self) -> None:
        if self.ended and not self.apps:
            then, self.ended = self.ended, None
            then()

    def forget(self, app: Installed) -> None:
        if self.apps.get(app.app) is app:
            del self.apps[app.app]
            self.keeper.tell("gone", app.app)
        app.end()
        after, app.after = app.after, []
        for then, _ in after:
            then()
        self._rest()
        self._ending()

    def _accept(self, *_: object) -> bool:
        link, _address = self.listening.accept()
        _, uid, _ = struct.unpack("3i", link.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid != os.getuid():
            link.close()
            return True
        Request(link, self.take)
        return True

    def take(self, request: dict, answer: Callable[[dict], None]) -> None:
        try:
            what = request.get("do")
            if what == "wake":
                # systemd's timer: something is due (wakeup.py).
                self.scheduler.flush()
                answer({"ok": True})
                return
            name = check_app_id(str(request.get("app", "")))
            if what == "review":
                # A command has removed the app or changed what it may: no notification of it stays that
                # should not.
                if name not in self.library.installed():
                    self.drop_question(name)
                self.review_notes(name)
                self.scheduler.reload(name)
                answer({"ok": True})
            elif what == "stop":
                self.stopped_by_the_person(name)
                if app := self.apps.get(name):
                    app.stop(request.get("now") is True, answer)
                else:
                    answer({"ok": True})
            elif what == "settings":
                self.library.info(name)
                token = request.get("token")
                token = token if isinstance(token, str) and token.isprintable() else ""
                self.show_settings(name, token[: client.TOKEN_AT_MOST])
                answer({"ok": True})
            elif what == "run" and request.get("background") is True:
                self.run_in_background(name, answer)
            elif what == "run":
                token = request.get("token")
                token = token if isinstance(token, str) and token.isprintable() else ""
                self.run(name, token[: client.TOKEN_AT_MOST], answer, self._item(name, request))
            else:
                answer({"ok": False, "why": "this helper does not know how to do that"})
        except Problem as problem:
            answer({"ok": False, "why": str(problem)})
        except Exception as error:  # noqa: BLE001
            # The one who asked must hear something, and the other apps go on.
            sys.excepthook(*sys.exc_info())
            answer({"ok": False, "why": f"the helper failed: {error!r}. Its log is in the state folder."})
        finally:
            self._rest()

    # --- the settings windows (ui/app_settings.py) ---

    def show_settings(self, app: str, token: str = "") -> None:
        if window := self.windows.get(app):
            window.present(token)
            return
        window = self.windows[app] = app_settings.AppSettings(self, app, icons.name_of(app))
        window.present(token)
        self._rest()

    def settings_closed(self, app: str) -> None:
        self.windows.pop(app, None)
        self._rest()

    def running(self, app: str) -> bool:
        return app in self.apps

    def stopped_by_the_person(self, app: str) -> None:
        """Its next start is a new one, as after Android's "Force stop". After logging out it is not."""
        self.drop_question(app)
        self.notes.cancel_all(app)
        self.scheduler.drop(app)
        folder = self.library.folder(app)
        if folder.is_dir():
            (folder / STOPPED).touch()

    def end_app(self, app: str, now: bool, then: Callable[[], None]) -> None:
        """`then` is called when nothing of the app is left."""
        self.stopped_by_the_person(app)
        if running := self.apps.get(app):
            running.stop(now, lambda _: then())
        else:
            then()

    def restart_app(self, app: str) -> None:
        if (running := self.apps.get(app)) and (again := running.restart()):
            again()

    def hold_app(self, app: str) -> bool:
        """While something of it is deleted, it is not started. False where something is being deleted
        already."""
        if app in self.busy:
            return False
        self.busy.add(app)
        self._rest()
        return True

    def release_app(self, app: str) -> None:
        self.busy.discard(app)
        self._rest()

    def change_setting(self, app: str, name: str, word: str) -> None:
        at_login = autostart.folder(self.settings_file.parent)
        manage.set_for_app(self.library, self.menu, app, name, word, at_login)
        self.review_notes(app)
        # At once, and not only when the file's monitor says so.
        if running := self.apps.get(app):
            running.review()

    def forget_files(self, app: str, keys: list[str] | None) -> None:
        """`keys` of picked files, or all of them. A running app loses them at once."""
        if (running := self.apps.get(app)) and running.files and not running.resting:
            running.files.forget(keys)
            return
        store = manage.picked(self.library, app)
        if keys is None:
            if store.file.exists():
                store.forget_all()
        else:
            for key in keys:
                store.drop(key)

    def uninstall(self, app: str, keep_data: bool) -> None:
        """Called in a thread of the window's."""
        at_login = autostart.folder(self.settings_file.parent)
        manage.uninstall(self.library, self.menu, self.logs, app, keep_data, at_login)

    def _item(self, app: str, request: dict) -> incoming.Item | None:
        """What `kite-droid` wants the app to be given, checked again: any program of the person's can talk
        to this socket."""
        if "uri" in request:
            uri = opening.address(request["uri"])
            claimed = self.library.info(app).get("links", [])
            if not uri or uri.partition(":")[0] not in claimed:
                raise Problem("This app does not take such a link.")
            return incoming.Item(uri=uri)
        if "path" in request:
            path = request["path"]
            if not isinstance(path, str) or not path.startswith("/") or "\0" in path:
                raise Problem("That is not a file.")
            return incoming.Item(paths=(path,))
        return None

    def run(
        self, name: str, token: str, answer: Callable[[dict], None], item: incoming.Item | None = None
    ) -> None:
        if self.ended:
            raise Problem("kite-droid is ending. Start the app again in a moment.")
        if name in self.busy:
            raise Problem("Something of this app is being deleted. Start it again in a moment.")
        app = self.apps.get(name)
        if app and app.closing:
            # It is saving what it has: started anew once it has gone.
            app.after.append((lambda: self.run(name, token, answer, item), answer))
            return
        if app and not app.failed and app.window:
            app.come_back(token)
            app = self.apps[name]
        else:
            if app:
                self.forget(app)
            app = self.apps[name] = Installed(self, name, token)
        if item:
            app.hand_over(item)
        app.ask(answer)

    # --- notifications ---

    def may_notify(self, app: str) -> bool:
        try:
            info = self.library.info(app)
            file = self.library.folder(app) / "settings.json"
            return permissions.allows(file, permissions.asked_by(info), "notifications")
        except Problem:
            return False

    def _notes_changed(self, all_gone: bool) -> None:
        if all_gone:
            # Not when the person has closed one: what they have put away stays away.
            for running in list(self.apps.values()):
                running.tell_unseen()
        self._rest()

    def review_notes(self, app: str) -> None:
        """Takes away what the app may no longer show."""
        if not self.may_notify(app):
            self.notes.cancel_all(app, lambda note: not note.ours)
        else:
            file = self.library.folder(app) / "settings.json"
            off = {key for key, one in settings.channels(file).items() if one["off"]}
            self.notes.cancel_all(app, lambda note: note.channel in off)
        if running := self.apps.get(app):
            running.tell_unseen()

    def switch_channel(self, app: str, key: str, on: bool) -> None:
        settings.switch_channel(self.library.folder(app) / "settings.json", key, on)
        self.review_notes(app)

    def pressed_note(
        self, app: str, key: str, which: str, reply: str, note: notifications.Note, token: str
    ) -> None:
        if key == notifications.OURS:
            self._pressed_ours(app, which, token)
            return
        if not self.may_notify(app):
            # Removed or taken back by a command that did not come through here.
            self.notes.cancel_all(app)
            self._rest()
            return
        if self.ended or app in self.busy:
            return
        button = note.buttons[int(which)] if which != "default" else None
        if button and button.reply and not reply:
            # The desktop cannot take a reply: the button opens the app.
            button, which = None, "default"
        screen = button.screen if button else note.screen
        words = {"key": key, "which": which, "reply": reply, "blob": button.blob if button else note.blob}
        running = self.apps.get(app)
        try:
            if running and running.failed:
                # Only the notice that says so is left of it.
                self.forget(running)
                running = self.apps.get(app)
            if running and running.closing:
                again = lambda: self.pressed_note(app, key, which, reply, note, token)
                running.after.append((again, _unheard))
            elif running:
                running.press(words, screen, token)
            else:
                started = self.apps[app] = Installed(self, app, token, background=not screen)
                started.at_login = False
                started.presses.append(words)
                started.ask(_unheard)
        except (Problem, OSError) as problem:
            print(f"kite-droidd: {app} cannot be started for a notification: {problem}", file=sys.stderr)
        self._rest()

    def _pressed_ours(self, app: str, which: str, token: str) -> None:
        running = self.apps.get(app)
        if which == "0":
            self.stopped_by_the_person(app)
            if running:
                running.stop(False, _unheard)
        elif running and not running.closing:
            running.come_back(token)
        self._rest()

    def run_in_background(self, name: str, answer: Callable[[dict], None]) -> None:
        """Starts an app without a window, where the person lets it run so and has not stopped it."""
        if self.ended:
            raise Problem("kite-droid is ending.")
        folder = self.library.folder(name)
        self.library.info(name)
        if (
            name in self.apps
            or name in self.busy
            or (folder / STOPPED).exists()
            or settings.decided(folder / "settings.json", autostart.NAME) is not True
        ):
            # Started a moment ago for an alarm, it still hears that the computer has started.
            if (running := self.apps.get(name)) and running.planned and not running.welcomed:
                running.at_login = True
            answer({"ok": True})
            return
        app = self.apps[name] = Installed(self, name, "", background=True)
        app.ask(answer)

    # --- "Let it keep running in the background?" ---

    def ask_background(self, app: str) -> None:
        """Asked once for each app, when it has used up the time its own word gives it. Not over a window
        of ours that fills the screen, and not while another question is open: then the next time."""
        try:
            file = self.library.folder(app) / "settings.json"
            if settings.was_asked(file, autostart.NAME):
                return
            title = life.clean(str(self.library.info(app)["label"]), 1) or app
        except Problem as problem:
            print(f"kite-droidd: {app}: {problem}", file=sys.stderr, flush=True)
            return
        running = self.apps.values()
        if (
            self.questions
            or permissions.asking()
            or share.sharing_now()
            or any(one.window and one.window.fills_the_screen() for one in running)
        ):
            return
        self.questions[app] = life.Notice(
            icons.name_of(app),
            f"Let {title} keep running in the background?",
            f"{title} is an Android app. It will go on when its window is closed, using memory and battery, "
            "and start when you log in, until you change this in its settings.",
            [
                ("Don't allow", lambda: self._answered(app, "off")),
                ("Allow", lambda: self._answered(app, "on")),
            ],
            lambda: self._answered(app, ""),
            focus="Don't allow",
            wait=ASK_WAIT_MS,
        )
        self._rest()

    def _answered(self, app: str, word: str) -> None:
        """`word` is "" where the question was closed without an answer."""
        if question := self.questions.pop(app, None):
            question.destroy()
        try:
            if word:
                self.change_setting(app, autostart.NAME, word)
            else:
                settings.note_asked(self.library.folder(app) / "settings.json", autostart.NAME)
        except (OSError, Problem) as problem:
            print(f"kite-droidd: {app}: the answer was not kept: {problem}", file=sys.stderr, flush=True)
        self._rest()

    def drop_question(self, app: str) -> None:
        """It is answered elsewhere, or the person has stopped or removed the app."""
        if question := self.questions.pop(app, None):
            question.destroy()
            self._rest()

    def _drop_questions(self) -> None:
        """Nothing is kept of a question that goes unanswered with the helper."""
        for question in self.questions.values():
            question.destroy()
        self.questions.clear()

    def end(self) -> None:
        self._drop_questions()
        self.notes.close_all()
        for window in list(self.windows.values()):
            window.close()
        for app in list(self.apps.values()):
            self.forget(app)
        if self.scheduler:
            self.scheduler.close()
        if self.idle_watch:
            self.idle_watch.close()
        self.keeper.close()
        self.memory.close()
        if self.monitor:
            self.monitor.close()


class Request:
    """One line from `kite-droid`, and one in answer. A client that says nothing is dropped."""

    def __init__(self, link: socket.socket, take: Callable) -> None:
        self.link, self.take = link, take
        self.line = bytearray()
        link.setblocking(False)
        self.reading = GLib.unix_fd_add_full(
            GLib.PRIORITY_DEFAULT, link.fileno(), GLib.IOCondition.IN | GLib.IOCondition.HUP, self._read
        )
        self.patience = GLib.timeout_add_seconds(END_SECONDS, self._silent)

    def _silent(self) -> bool:
        self.patience = 0
        GLib.source_remove(self.reading)
        self.link.close()
        return False

    def _read(self, *_: object) -> bool:
        try:
            data = self.link.recv(client.LINE_AT_MOST)
        except BlockingIOError:
            return True
        except OSError:
            data = b""
        self.line += data
        if data and b"\n" not in self.line and len(self.line) <= client.LINE_AT_MOST:
            return True
        self.reading = 0
        GLib.source_remove(self.patience)
        self.patience = 0
        try:
            request = json.loads(self.line.partition(b"\n")[0]) if b"\n" in self.line else None
        except (ValueError, RecursionError):
            request = None
        if isinstance(request, dict) and len(self.line) <= client.LINE_AT_MOST:
            self.take(request, self.answer)
        else:
            self.link.close()
        return False

    def answer(self, said: dict) -> None:
        # A client that has gone needs no answer.
        with contextlib.suppress(OSError):
            self.link.send(json.dumps(said).encode() + b"\n", socket.MSG_NOSIGNAL)
        self.link.close()


def _room_for_files() -> None:
    """Programs that we start get the same, as apps have on Android."""
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    most = FILES_AT_MOST if hard == resource.RLIM_INFINITY else min(FILES_AT_MOST, hard)
    if soft != resource.RLIM_INFINITY and soft < most:
        resource.setrlimit(resource.RLIMIT_NOFILE, (most, hard))


def _given_socket() -> socket.socket | None:
    """The socket that systemd listens on for us."""
    if os.environ.get("LISTEN_PID") != str(os.getpid()) or os.environ.get("LISTEN_FDS") != "1":
        return None
    os.set_inheritable(3, False)
    return socket.socket(fileno=3)


def serve(change: Callable = lambda words: words, parts: Parts | None = None) -> int:
    """The helper. `change` and `parts` are for the tests, which run in a container."""
    _room_for_files()
    where = paths.find()
    folder = where.sockets
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    folder.chmod(0o700)
    lock = open(folder / "helper.lock", "a")  # noqa: SIM115 - held as long as the helper lives
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("kite-droidd: another helper is running", file=sys.stderr)
        return 0
    # Pictures for players that a helper which was killed left behind.
    if (folder / "art").is_dir():
        shutil.rmtree(folder / "art")
    listening = _given_socket()
    own = listening is None
    if own:
        (folder / client.SOCKET).unlink(missing_ok=True)
        listening = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listening.bind(str(folder / client.SOCKET))
        listening.listen()
    Gtk.init()
    loop = GLib.MainLoop()

    def find_parts() -> Parts:
        found = parts or setup.ready(where)
        if not found:
            raise Problem("Android is not prepared. Start the app from the menu or with `kite-droid run`.")
        return found

    library = Library(where.apps)
    drawing = _desktop(where.android / "native")
    sound, camera = (where.android / f"bridge/libkd_{name}.so" for name in ("speaker", "view"))
    helper = Helper(
        folder,
        library,
        find_parts,
        listening,
        loop,
        change,
        drawing,
        where.logs,
        where.settings,
        sound,
        camera,
    )
    for number in (signal.SIGTERM, signal.SIGINT):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, number, lambda: helper.stop_all(loop.quit) or False)
    print(client.READY, flush=True)
    # Nothing more is said there, and whoever started us must not wait for it.
    with open(os.devnull, "w") as nothing:
        os.dup2(nothing.fileno(), sys.stdout.fileno())
    try:
        loop.run()
    finally:
        if own:
            (folder / client.SOCKET).unlink(missing_ok=True)
        helper.end()
        fcntl.flock(lock, fcntl.LOCK_UN)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="kite-droidd", description=__doc__)
    parser.add_argument("--app", nargs=3, action="append", metavar=("SOCKET", "APP_ID", "TITLE"))
    arguments = parser.parse_args()
    if not arguments.app:
        return serve()
    Gtk.init()
    loop = GLib.MainLoop()
    apps: set[App] = set()

    def gone(app: App) -> None:
        apps.discard(app)
        if not apps:
            loop.quit()

    theme = Theme()
    for socket_path, app_id, title in arguments.app:
        app = App(socket_path, check_app_id(app_id), title, theme, gone)
        # Beside the socket, in a folder for each app.
        folder = Path(socket_path).parent / app_id
        folder.mkdir(exist_ok=True, mode=0o700)
        app.open_files(folder, title)
        # For development: the build's own libraries, if there are any.
        built = Path(__file__).resolve().parents[2] / "build/bridge"
        app.open_sound(built / "libkd_speaker.so")
        app.open_camera(built / "libkd_view.so")
        app.open_screen(built / "libkd_view.so")
        apps.add(app)
    print("kite-droidd: listening", flush=True)
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
