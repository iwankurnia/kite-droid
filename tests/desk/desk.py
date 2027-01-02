"""A desktop that nobody sees, for tests: a private session bus, a headless sway, PipeWire with a silent
speaker, and the portals. It runs inside the container `kite-droid-desk` and nowhere else.

    with Desk() as desk:
        desk.start(["some", "program"])

Leaving the block ends everything the desktop or the test started on it, also after an error.
"""

import json
import os
import select
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Self

import gi
from pointer import Pointer
from programs import DeskError, Programs

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

RENDER_NODE = Path("/dev/dri/renderD128")
SIZE = (1280, 800)
SCREEN = "HEADLESS-1"
# How long any one part of the desktop may take to answer, in seconds.
# An upper limit only: more than one session may share the computer.
PATIENCE = 20

SWAY_CONFIG = """output {screen} resolution {width}x{height}
default_border none
focus_follows_mouse no
exec printf '%s\\n%s\\n' "$WAYLAND_DISPLAY" "$SWAYSOCK" > "$XDG_RUNTIME_DIR/sway-ready"
"""
# The only speaker there is: what is played into it goes nowhere.
SILENT_SPEAKER = """context.objects = [
  { factory = adapter
    args = { factory.name = support.null-audio-sink  node.name = silent-speaker
             node.description = "Silent speaker"  media.class = Audio/Sink  object.linger = true
             audio.position = [ FL FR ] } }
]
"""
PORTALS = """[preferred]
default=gtk
org.freedesktop.impl.portal.ScreenCast=wlr
org.freedesktop.impl.portal.Screenshot=wlr
"""
# The test's own screen, without the chooser that would want a click.
SCREENCAST = """[screencast]
output_name={screen}
chooser_type=none
"""
# A still picture is how a test knows the desktop has finished: nothing may blink. GTK asks the portal for
# these, and the portal asks GSettings; a settings.ini of GTK's own would not be looked at.
DESKTOP_SETTINGS = """[org/gnome/desktop/interface]
cursor-blink=false
enable-animations=false
"""


def in_container() -> bool:
    return Path("/run/.containerenv").exists() or Path("/.dockerenv").exists()


def wait_for(condition: Callable[[], object], what: str):
    """The condition's first true answer, looked for every 20 ms where nothing can tell us."""
    deadline = time.monotonic() + PATIENCE
    while not (answer := condition()):
        if time.monotonic() > deadline:
            raise DeskError(f"waited {PATIENCE} s for {what}")
        time.sleep(0.02)
    return answer


class Desk:
    def __init__(self, gpu: bool = False, size: tuple[int, int] = SIZE):
        self.gpu = gpu
        self.width, self.height = size
        self.folder: Path | None = None
        self.pointer: Pointer | None = None
        self.programs: Programs | None = None

    def __enter__(self) -> Self:
        if not in_container():
            raise DeskError("the hidden desktop runs in its container only: tools/kd test")
        if self.gpu and not os.access(RENDER_NODE, os.R_OK | os.W_OK):
            raise DeskError(f"gpu=True needs {RENDER_NODE} in the container: tools/kd test passes it in")
        try:
            self._start_all()
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, *error: object) -> None:
        self.close()

    def start(self, command: list[str], name: str = "", **options) -> subprocess.Popen:
        """Starts a program on the desktop; see `Programs.start`."""
        return self.programs.start(command, name, **options)

    def run(self, command: list[str]) -> bytes:
        """Runs a program on the desktop to its end and gives what it printed."""
        return self.programs.run(command)

    def set_looks(self, dark: bool, text_scale: float) -> None:
        """What the desktop's settings say of dark and of the text's size; GSettings watches the file."""
        extra = f"color-scheme='{'prefer-dark' if dark else 'default'}'\ntext-scaling-factor={text_scale}\n"
        keyfile = self.folder / "home/.config/glib-2.0/settings/keyfile"
        keyfile.write_text(DESKTOP_SETTINGS + extra)

    def log(self, name: str) -> str:
        return self.programs.log(name)

    def pid_of(self, name: str) -> int:
        """The process number of the program started under this name."""
        return self.programs.named[name]

    def windows(self) -> list[str]:
        """The titles of the windows that are open."""
        tree = [json.loads(self.run(["swaymsg", "-t", "get_tree"]))]
        titles = []
        while tree:
            node = tree.pop()
            tree += node.get("nodes", []) + node.get("floating_nodes", [])
            if node.get("pid"):
                titles.append(node.get("name") or "")
        return titles

    def close(self) -> None:
        """Ends every process of this desktop and removes its folder. Safe to call twice."""
        if self.pointer:
            self.pointer.close()
            self.pointer = None
        try:
            if self.programs:
                self.programs.end()
                self.programs = None
        finally:
            if self.folder:
                shutil.rmtree(self.folder, ignore_errors=True)
                self.folder = None

    def _start_all(self) -> None:
        self.folder = Path(tempfile.mkdtemp(prefix="kd-desk-"))
        self._make_home()
        self._start_bus()
        self._start_sway()
        self.pointer = Pointer(str(self.folder / "run" / self.programs.environment["WAYLAND_DISPLAY"]))
        # A keyboard that is always there, typing nothing. Without it each `wtype` brings the only keyboard,
        # and a window loses the first key while it is still learning that it has one.
        self.start(["wtype", "-s", str(24 * 60 * 60 * 1000)], name="keyboard")
        self._start_sound()
        self._start_portals()

    def _make_home(self) -> None:
        home, runtime = self.folder / "home", self.folder / "run"
        config = home / ".config"
        for folder in (self.folder / "logs", config):
            folder.mkdir(parents=True)
        runtime.mkdir(mode=0o700)
        files = {
            self.folder / "sway.conf": SWAY_CONFIG.format(
                screen=SCREEN, width=self.width, height=self.height
            ),
            config / "pipewire/pipewire.conf.d/silent.conf": SILENT_SPEAKER,
            config / "xdg-desktop-portal/portals.conf": PORTALS,
            config / "xdg-desktop-portal-wlr/config": SCREENCAST.format(screen=SCREEN),
            config / "glib-2.0/settings/keyfile": DESKTOP_SETTINGS,
        }
        for path, content in files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        os.mkfifo(runtime / "sway-ready")
        # Made from nothing: no variable of whoever runs the tests reaches the desktop.
        environment = {
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "LANG": "C.UTF-8",
            "HOME": str(home),
            "XDG_RUNTIME_DIR": str(runtime),
            "XDG_CONFIG_HOME": str(config),
            "XDG_CURRENT_DESKTOP": "sway",
            "XDG_SESSION_TYPE": "wayland",
            "GSETTINGS_BACKEND": "keyfile",
            "GDK_BACKEND": "wayland",
            "GTK_A11Y": "none",
            "WLR_BACKENDS": "headless",
            "WLR_LIBINPUT_NO_DEVICES": "1",
        }
        if self.gpu:
            environment |= {"WLR_RENDERER": "gles2", "WLR_RENDER_DRM_DEVICE": str(RENDER_NODE)}
        else:
            environment |= {"WLR_RENDERER": "pixman", "GSK_RENDERER": "cairo"}
        self.programs = Programs(self.folder / "logs", environment)

    def _start_bus(self) -> None:
        address = f"unix:path={self.folder / 'run/bus'}"
        command = ["dbus-daemon", "--session", f"--address={address}", "--nofork", "--nopidfile"]
        bus = self.start([*command, "--print-address=1"], stdout=subprocess.PIPE)
        # It prints its address once it listens.
        if not select.select([bus.stdout], [], [], PATIENCE)[0] or not bus.stdout.readline():
            raise DeskError(f"the session bus did not start:\n{self.log('dbus-daemon')}")
        bus.stdout.close()
        self.programs.environment["DBUS_SESSION_BUS_ADDRESS"] = address

    def _start_sway(self) -> None:
        # Opened before sway starts, without waiting for it: sway writes here once it takes windows.
        ready = os.open(self.folder / "run/sway-ready", os.O_RDONLY | os.O_NONBLOCK)
        try:
            sway = self.start(["sway", "--config", str(self.folder / "sway.conf")])
            said = b""
            deadline = time.monotonic() + PATIENCE
            while said.count(b"\n") < 2:
                if sway.poll() is not None or time.monotonic() > deadline:
                    raise DeskError(f"sway did not start:\n{self.log('sway')}")
                if select.select([ready], [], [], 0.1)[0]:
                    data = os.read(ready, 4096)
                    said += data
                    if not data:
                        time.sleep(0.01)
        finally:
            os.close(ready)
        display, control = said.decode().split()
        self.programs.environment |= {"WAYLAND_DISPLAY": display, "SWAYSOCK": control}

    def _start_sound(self) -> None:
        self.start(["pipewire"])
        wait_for((self.folder / "run/pipewire-0").exists, "PipeWire's socket")
        self.start(["wireplumber"])

        def speaker_is_default() -> bool:
            command = ["wpctl", "inspect", "@DEFAULT_AUDIO_SINK@"]
            done = subprocess.run(command, env=self.programs.environment, capture_output=True, check=False)
            return b"silent-speaker" in done.stdout

        wait_for(speaker_is_default, "WirePlumber to take the silent speaker")

    def _start_portals(self) -> None:
        backends = {
            "org.freedesktop.impl.portal.desktop.gtk": "/usr/libexec/xdg-desktop-portal-gtk",
            "org.freedesktop.impl.portal.desktop.wlr": "/usr/libexec/xdg-desktop-portal-wlr",
            "org.freedesktop.impl.portal.PermissionStore": "/usr/libexec/xdg-permission-store",
        }
        for program in backends.values():
            self.start([program])
        self._wait_for_names(list(backends))
        # Last: it asks the others what they can do as it starts.
        self.start(["/usr/libexec/xdg-desktop-portal"])
        self._wait_for_names(["org.freedesktop.portal.Desktop"])

    def _wait_for_names(self, names: list[str]) -> None:
        """Returns once each name has an owner on the private bus; the bus tells us."""
        flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
        address = self.programs.environment["DBUS_SESSION_BUS_ADDRESS"]
        bus = Gio.DBusConnection.new_for_address_sync(address, flags, None, None)
        missing = set(names)
        context = GLib.MainContext.default()
        watches = [
            Gio.bus_watch_name_on_connection(
                bus, name, Gio.BusNameWatcherFlags.NONE, lambda _, found, owner: missing.discard(found), None
            )
            for name in names
        ]
        late = []
        timer = GLib.timeout_add_seconds(PATIENCE, lambda: late.append(True))
        while missing and not late:
            context.iteration(True)
        for watch in watches:
            Gio.bus_unwatch_name(watch)
        if not late:
            GLib.source_remove(timer)
        bus.close_sync(None)
        if missing:
            raise DeskError(f"no {', '.join(sorted(missing))} on the session bus after {PATIENCE} s")
