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
import fcntl
import json
import locale
import os
import secrets
import signal
import socket
import struct
import sys
from collections.abc import Callable
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
# Without it a window's surface is only a GdkToplevel to Python, with no way to name it (T94).
gi.require_version("GdkWayland", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import GLib, Gtk

from . import box, client, hostlibs, icons, messages, paths
from .connection import READ_LAST, Connection
from .library import Library, package_files
from .messages import BadMessage, Hello, Message, Present, UnknownRequest
from .paths import Problem, check_app_id
from .theme import Theme
from .toolbox import Parts
from .window import AppWindow

IDLE_SECONDS = 10
# How long an app has to show its first picture before the one who asked is told.
START_SECONDS = 60
# How long an app has to end by itself, once its link is closed.
END_SECONDS = 5
# How much of what an app's box printed is kept, to say why it did not start.
TAIL = 4096
RENDER_NODE = Path("/dev/dri/renderD128")


class App:
    """One app's socket, connection and window."""

    def __init__(self, path: str, app_id: str, title: str, theme: Theme, gone: Callable) -> None:
        self.theme = theme
        self.path, self.app_id, self.title, self.gone = path, app_id, title, gone
        self.connection: Connection | None = None
        self.window: AppWindow | None = None
        self.welcomed = False
        self.greeted = False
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

    def open_window(self, token: str = "") -> AppWindow:
        return AppWindow(self.app_id, self.title, self._send, self._shut, self._drop, self.theme, token)

    def _send(self, message: dict) -> None:
        # Nothing before the answer to `hello`.
        if self.welcomed and self.connection:
            self.connection.send(message)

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
        elif isinstance(message, UnknownRequest):
            self.connection.send({"id": message.id, "ok": False, "why": "unknown", "errno": 0})
        else:
            self.window.take(message)
            if isinstance(message, Present):
                self.drawn()

    def drawn(self) -> None:
        """The app has sent a picture."""

    def _welcome(self, hello: Hello, state: dict) -> None:
        if not self.connection:
            return
        name = (locale.getlocale()[0] or "en_GB").replace("_", "-")
        self.connection.send(
            {
                "id": hello.id,
                "ok": True,
                "version": min(hello.version, messages.VERSION),
                "features": [],
                "density": state["density"],
                "size": [state["w"], state["h"]],
                "dark": state["dark"],
                "font": state["font"],
                "locale": name,
            }
        )
        self.welcomed = True

    def _shut(self) -> None:
        self._drop("the window was closed")

    def _closed(self, why: str) -> None:
        print(f"kite-droidd: {self.app_id}: {why}", file=sys.stderr, flush=True)
        if self.window:
            self.window.destroy()
        self.gone(self)


class Installed(App):
    """An installed app that is being started or runs: its box too."""

    def __init__(self, helper: "Helper", app: str, token: str) -> None:
        self.helper, self.app = helper, app
        self.running: box.Running | None = None
        self.held = -1
        self.pidfd = -1
        self.watches: list[int] = []
        self.timers: dict[str, int] = {}
        self.output = bytearray()
        self.shown = False
        self.failed = False
        # Those who asked for a start and wait to hear how it went.
        self.waiting: list[Callable[[dict], None]] = []
        library = helper.library
        sockets = helper.folder / "apps"
        sockets.mkdir(parents=True, exist_ok=True, mode=0o700)
        with library.locked():
            info = library.info(app)
            version = library.current(app)
            self.version = version
            super().__init__(
                str(sockets / secrets.token_hex(8)),
                icons.name_of(app),
                info["label"],
                helper.theme,
                lambda _: None,
            )
            try:
                self.window = self.open_window(token)
                icon = version / "icons/128.png"
                self.window.splash(str(icon) if icon.is_file() else None, info.get("splash", 0))
                self.held = library.hold(app)
                self._start(version)
            except BaseException:
                self.end()
                raise
        self.timers["start"] = GLib.timeout_add_seconds(START_SECONDS, self._slow)

    def _start(self, version: Path) -> None:
        parts = self.helper.parts
        description = box.Box(
            self.app,
            system=parts.system,
            apex=parts.apex,
            prepared=parts.prepared,
            jar=parts.jar,
            libraries=parts.libraries,
            package=package_files(version),
            data=self.helper.library.folder(self.app) / "data",
            link=Path(self.path),
            **self.helper.drawing,
        )
        command = [*box.RUNTIME, "org.kitedroid.Main", "--app", description.package_folder]
        read, write = os.pipe()
        self.read = read
        try:
            self.running = box.start(
                description, command, change=self.helper.change, stdout=write, stderr=write
            )
        except BaseException:
            os.close(write)
            write = -1
            # What bubblewrap itself said of it.
            with contextlib.suppress(OSError):
                os.set_blocking(read, False)
                sys.stderr.buffer.write(os.read(read, TAIL))
            os.close(read)
            raise
        finally:
            if write >= 0:
                os.close(write)
        self._watch(read, self._printed)
        self.running.log.setblocking(False)
        self._watch(self.running.log.fileno(), self._logged)
        self.pidfd = os.pidfd_open(self.running.process.pid)
        self._watch(self.pidfd, self._exited, GLib.PRIORITY_DEFAULT)

    def _watch(self, fd: int, then: Callable, priority: int = READ_LAST) -> None:
        when = GLib.IOCondition.IN | GLib.IOCondition.HUP
        self.watches.append(GLib.unix_fd_add_full(priority, fd, when, then))

    def _printed(self, fd: int, _: object) -> bool:
        piece = os.read(fd, 65536)
        self.output = (self.output + piece)[-TAIL:]
        return bool(piece)

    def _logged(self, *_: object) -> bool:
        # Android stops when nobody takes its log. Showing it is for later (M3.5).
        try:
            return bool(self.running.log.recv(8192))
        except BlockingIOError:
            return True
        except OSError:
            return False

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
            return
        self.shown = True
        self._cancel("start")
        self.window.uncover()
        self.helper.library.started(self.app, self.version)
        self._answer({"ok": True})

    def _slow(self) -> bool:
        del self.timers["start"]
        self._answer({"ok": False, "why": f"{self.title} has not shown anything yet; it is still starting."})
        return False

    def _cancel(self, name: str) -> None:
        if timer := self.timers.pop(name, 0):
            GLib.source_remove(timer)

    def _shut(self) -> None:
        """The person closed the window."""
        if not self.shown or not self.connection:
            self._answer({"ok": False, "why": f"{self.title} was closed before it had started."})
            self.helper.forget(self)
        else:
            self._drop("the window was closed")

    def _closed(self, why: str) -> None:
        print(f"kite-droidd: {self.app}: {why}", file=sys.stderr, flush=True)
        self.connection = None
        if not self.shown:
            # The box's end says what happened; make sure that it comes.
            self.running.process.kill()
            return
        if self.window:
            self.window.destroy()
            self.window = None
        self.timers["end"] = GLib.timeout_add_seconds(END_SECONDS, self._kill)

    def _kill(self) -> bool:
        del self.timers["end"]
        self.running.process.kill()
        return False

    def _exited(self, *_: object) -> bool:
        code = self.running.process.wait()
        if self.shown or not self.window:
            self.helper.forget(self)
            return False
        # What it printed last may still be on its way.
        os.set_blocking(self.read, False)
        with contextlib.suppress(OSError):
            while piece := os.read(self.read, TAIL):
                self.output = (self.output + piece)[-TAIL:]
        sys.stderr.buffer.write(bytes(self.output))
        why = f"{self.title} did not start (it ended with code {code})."
        if (self.helper.library.folder(self.app) / "previous").is_symlink():
            why += " The version before it is still kept, and its data is as it is."
        print(f"kite-droidd: {self.app}: {why}", file=sys.stderr, flush=True)
        self._release()
        self.failed = True
        self.window.say(why)
        self._answer({"ok": False, "why": why})
        return False

    def _release(self) -> None:
        """Lets go of the box and all that belongs to it. Safe to call twice."""
        for watch in self.watches:
            # A watch that gave up by itself is gone already.
            if GLib.main_context_default().find_source_by_id(watch):
                GLib.source_remove(watch)
        self.watches.clear()
        for name in list(self.timers):
            self._cancel(name)
        self._stop_listening()
        if self.connection:
            connection, self.connection = self.connection, None
            connection.closed = lambda _: None
            connection.close("ended")
        if self.running:
            self.running.close()
            self.running = None
            os.close(self.read)
        if self.pidfd >= 0:
            os.close(self.pidfd)
            self.pidfd = -1
        if self.held >= 0:
            os.close(self.held)
            self.held = -1

    def end(self) -> None:
        """Ends the app, whatever state it is in."""
        self._release()
        if self.window:
            self.window.destroy()
            self.window = None
        self._answer({"ok": False, "why": f"{self.title} was ended."})


def _drawing(parts: Parts) -> dict:
    """What a box needs to draw with this computer's graphics chip. Nothing where there is none or its
    libraries are missing: Android then draws on the processor."""
    program = parts.libraries.parent / "bridge/kd_host"
    if not program.is_file() or not os.access(RENDER_NODE, os.R_OK | os.W_OK):
        return {}
    found = hostlibs.find()
    if hostlibs.problem(found):
        return {}
    files = {place: file for place, file in found.files.items() if ":" not in str(file)}
    return {"desktop": files | {"kd_host": program}, "chip": box.Chip.find(RENDER_NODE)}


class Helper:
    """The apps that run, and the socket that `kite-droid` talks on."""

    def __init__(
        self,
        folder: Path,
        library: Library,
        parts: Parts,
        listening: socket.socket,
        loop: GLib.MainLoop,
        change: Callable,
        drawing: dict,
    ) -> None:
        self.folder, self.library, self.parts, self.loop = folder, library, parts, loop
        self.change, self.drawing = change, drawing
        self.theme = Theme()
        self.apps: dict[str, Installed] = {}
        self.idle = 0
        self.listening = listening
        GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, listening.fileno(), GLib.IOCondition.IN, self._accept)
        self._rest()

    def _rest(self) -> None:
        """Starts the count towards the end where nothing runs, and stops it where something does."""
        if self.idle and self.apps:
            GLib.source_remove(self.idle)
            self.idle = 0
        elif not self.apps and not self.idle:
            self.idle = GLib.timeout_add_seconds(IDLE_SECONDS, lambda: self.loop.quit() or False)

    def forget(self, app: Installed) -> None:
        app.end()
        if self.apps.get(app.app) is app:
            del self.apps[app.app]
        self._rest()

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
            name = check_app_id(str(request.get("app", "")))
            if what == "stop":
                if app := self.apps.get(name):
                    self.forget(app)
                answer({"ok": True})
            elif what == "run":
                token = request.get("token")
                token = token if isinstance(token, str) and token.isprintable() else ""
                self.run(name, token[: client.TOKEN_AT_MOST], answer)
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

    def run(self, name: str, token: str, answer: Callable[[dict], None]) -> None:
        app = self.apps.get(name)
        if app and not app.failed and app.window:
            app.window.activate(token)
        else:
            if app:
                self.forget(app)
            app = self.apps[name] = Installed(self, name, token)
        app.ask(answer)

    def end(self) -> None:
        for app in list(self.apps.values()):
            app.end()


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


def _given_socket() -> socket.socket | None:
    """The socket that systemd listens on for us."""
    if os.environ.get("LISTEN_PID") != str(os.getpid()) or os.environ.get("LISTEN_FDS") != "1":
        return None
    os.set_inheritable(3, False)
    return socket.socket(fileno=3)


def serve(change: Callable = lambda words: words, parts: Parts | None = None) -> int:
    """The helper. `change` and `parts` are for the tests, which run in a container."""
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
    listening = _given_socket()
    own = listening is None
    if own:
        (folder / client.SOCKET).unlink(missing_ok=True)
        listening = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listening.bind(str(folder / client.SOCKET))
        listening.listen()
    Gtk.init()
    loop = GLib.MainLoop()
    parts = parts or Parts.find(where.android)
    helper = Helper(folder, Library(where.apps), parts, listening, loop, change, _drawing(parts))
    for number in (signal.SIGTERM, signal.SIGINT):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, number, lambda: loop.quit() or False)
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
    apps.update(App(*given, theme, gone) for given in arguments.app)
    print("kite-droidd: listening", flush=True)
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
