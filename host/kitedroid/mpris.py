"""An app's media session as an MPRIS player on the session bus, so that media keys, the panel and the lock
screen control it (docs/PROTOCOL.md). One per app, each on a connection of its own, as every player lives at
the same path. Nothing polls: where the playing has got to is worked out when somebody asks, and nothing here
waits for another program."""

import hashlib
import os
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from gi.repository import GdkPixbuf, Gio, GLib

from . import icons
from .notifications import one_line

PREFIX = "org.mpris.MediaPlayer2.kitedroid."
PATH = "/org/mpris/MediaPlayer2"
ROOT = "org.mpris.MediaPlayer2"
PLAYER = "org.mpris.MediaPlayer2.Player"
PROPERTIES = "org.freedesktop.DBus.Properties"
NO_TRACK = "/org/mpris/MediaPlayer2/TrackList/NoTrack"
WORDS_AT_MOST = 200
# A new picture is a file written, so an app that never stops changing it gets one this often.
PICTURE_SECONDS = 2.0
# Further than this from where the playing would have got to, and the app has jumped.
JUMP_MS = 2000

API = f"""<node>
<interface name="{ROOT}">
<method name="Raise"/><method name="Quit"/>
<property name="CanQuit" type="b" access="read"/><property name="CanRaise" type="b" access="read"/>
<property name="HasTrackList" type="b" access="read"/><property name="Identity" type="s" access="read"/>
<property name="DesktopEntry" type="s" access="read"/>
<property name="SupportedUriSchemes" type="as" access="read"/>
<property name="SupportedMimeTypes" type="as" access="read"/>
</interface>
<interface name="{PLAYER}">
<method name="Next"/><method name="Previous"/><method name="Pause"/><method name="PlayPause"/>
<method name="Stop"/><method name="Play"/>
<method name="Seek"><arg type="x" direction="in"/></method>
<method name="SetPosition"><arg type="o" direction="in"/><arg type="x" direction="in"/></method>
<method name="OpenUri"><arg type="s" direction="in"/></method>
<signal name="Seeked"><arg type="x"/></signal>
<property name="PlaybackStatus" type="s" access="read"/><property name="Rate" type="d" access="read"/>
<property name="MinimumRate" type="d" access="read"/><property name="MaximumRate" type="d" access="read"/>
<property name="Metadata" type="a{{sv}}" access="read"/><property name="Volume" type="d" access="readwrite"/>
<property name="Position" type="x" access="read"/>
<property name="CanGoNext" type="b" access="read"/><property name="CanGoPrevious" type="b" access="read"/>
<property name="CanPlay" type="b" access="read"/><property name="CanPause" type="b" access="read"/>
<property name="CanSeek" type="b" access="read"/><property name="CanControl" type="b" access="read"/>
</interface></node>"""


@dataclass(frozen=True)
class State:
    status: str  # "playing", "paused" or "stopped"
    title: str = ""
    artist: str = ""
    album: str = ""
    duration: int = 0  # milliseconds; 0 where the app does not say
    position: int = 0
    speed: float = 1.0
    can: frozenset[str] = frozenset()


def bus_name(app: str) -> str:
    """A name that D-Bus takes, and that no other app's id gives."""
    part = "app_" + re.sub(r"[^A-Za-z0-9]", lambda found: f"_{ord(found[0]):02x}", app)
    if len(PREFIX + part) > 255:
        part = "app__" + hashlib.sha256(app.encode()).hexdigest()
    return PREFIX + part


class Player:
    """`command(what, position)` takes what the person asks for: only what the app's session offers."""

    def __init__(
        self,
        app: str,
        label: str,
        folder: Path,
        command: Callable[[str, int], None],
        clock: Callable[[], float],
        timer: Callable,
    ) -> None:
        self.app, self.folder, self.command, self.clock, self.timer = app, folder, command, clock, timer
        self.label = one_line(label, WORDS_AT_MOST)
        self.state: State | None = None
        self.at = 0.0
        self.track = 0
        self.bus: Gio.DBusConnection | None = None
        self.connecting = self.closed = False
        self.owned = 0
        self.told: dict[str, GLib.Variant] = {}
        self.picture: tuple[int, int, bytes] | None = None  # the app's latest
        self.drawn: tuple[int, int, bytes] | None = None  # the one in the file
        self.file: Path | None = None
        self.written = -PICTURE_SECONDS
        self.number = 0
        self.later: Callable | None = None

    # --- what the app says ---

    def show(self, state: State | None, picture: tuple[int, int, bytes] | None) -> None:
        before, jumped = self.state, False
        if state:
            words = (state.title, state.artist, state.album, state.duration)
            if not before or words != (before.title, before.artist, before.album, before.duration):
                self.track += 1
            elif abs(state.position - self.position()) > JUMP_MS:
                jumped = True
        self.state, self.at = state, self.clock()
        self.picture = picture if state else None
        if not state:
            self._drop_name()
            self._draw()
            return
        self._draw()
        if not self.bus:
            self._connect()
            return
        self._own_name()
        self._tell()
        if jumped:
            self._emit(PLAYER, "Seeked", GLib.Variant("(x)", (self.position() * 1000,)))

    def position(self) -> int:
        """In milliseconds, now."""
        if not (state := self.state):
            return 0
        position = state.position
        if state.status == "playing":
            position += int((self.clock() - self.at) * 1000 * state.speed)
        return max(0, min(position, state.duration) if state.duration else position)

    def close(self) -> None:
        self.show(None, None)
        self.closed = True
        if self.bus:
            self.bus.close(None, None)
            self.bus = None

    # --- the picture ---

    def _draw(self) -> None:
        if self.later:
            self.later()
            self.later = None
        if self.picture == self.drawn:
            return
        wait = self.written + PICTURE_SECONDS - self.clock()
        if self.picture and wait > 0:
            self.later = self.timer(wait, self._draw_later)
            return
        if self.file:
            self.file.unlink(missing_ok=True)
        self.file, self.drawn = None, None
        if not self.picture:
            return
        width, height, pixels = self.picture
        self.number += 1
        # A new name each time: desktops keep a picture by its address.
        file = self.folder / f"{bus_name(self.app).removeprefix(PREFIX)}-{os.getpid()}-{self.number}.png"
        self.written = self.clock()
        try:
            self.folder.mkdir(mode=0o700, exist_ok=True)
            data = GLib.Bytes.new(pixels)
            buffer = GdkPixbuf.Pixbuf.new_from_bytes(
                data, GdkPixbuf.Colorspace.RGB, True, 8, width, height, 4 * width
            )
            buffer.savev(str(file), "png", [], [])
        except (OSError, GLib.Error) as error:
            print(f"kite-droidd: {self.app}: no picture for the player: {error}", file=sys.stderr)
            file.unlink(missing_ok=True)
            return
        self.file, self.drawn = file, self.picture

    def _draw_later(self) -> None:
        self.later = None
        self._draw()
        self._tell()

    # --- the bus ---

    def _connect(self) -> None:
        if self.connecting or self.closed:
            return
        self.connecting = True
        flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
        flags |= Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
        try:
            address = Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None)
        except GLib.Error as error:
            print(f"kite-droidd: {self.app}: no media keys: {error.message}", file=sys.stderr)
            self.closed = True
            return
        Gio.DBusConnection.new_for_address(address, flags, None, None, self._connected)

    def _connected(self, _source: object, result: Gio.AsyncResult) -> None:
        self.connecting = False
        try:
            bus = Gio.DBusConnection.new_for_address_finish(result)
        except GLib.Error as error:
            print(f"kite-droidd: {self.app}: no media keys: {error.message}", file=sys.stderr)
            return
        # Losing the bus must not end the helper.
        bus.set_exit_on_close(False)
        if self.closed:
            bus.close(None, None)
            return
        for interface in Gio.DBusNodeInfo.new_for_xml(API).interfaces:
            bus.register_object(PATH, interface, self._called, self._get, self._set)
        self.bus = bus
        if self.state:
            self._own_name()
            self._tell()

    def _own_name(self) -> None:
        if not self.owned:
            # What was told to an earlier holder of the name is told to nobody now.
            self.told = self._changing()
            self.owned = Gio.bus_own_name_on_connection(
                self.bus, bus_name(self.app), Gio.BusNameOwnerFlags.DO_NOT_QUEUE, None, None
            )

    def _drop_name(self) -> None:
        if self.owned:
            Gio.bus_unown_name(self.owned)
            self.owned = 0

    def _emit(self, interface: str, signal: str, words: GLib.Variant) -> None:
        if self.bus and self.owned:
            self.bus.emit_signal(None, PATH, interface, signal, words)

    def _tell(self) -> None:
        """What has changed since it was last told."""
        if not self.state or not self.owned:
            return
        now = self._changing()
        changed = {name: value for name, value in now.items() if self.told.get(name) != value}
        self.told = now
        if changed:
            words = GLib.Variant("(sa{sv}as)", (PLAYER, changed, []))
            self._emit(PROPERTIES, "PropertiesChanged", words)

    # --- the properties ---

    def _changing(self) -> dict[str, GLib.Variant]:
        """The player's properties that change, but for the position, which nobody is told of."""
        state = self.state or State("stopped")
        status = state.status.capitalize()
        rate = state.speed if state.speed > 0 else 1.0
        can = {
            "CanGoNext": "next",
            "CanGoPrevious": "previous",
            "CanPlay": "play",
            "CanPause": "pause",
            "CanSeek": "seek",
        }
        found = {name: GLib.Variant("b", word in state.can) for name, word in can.items()}
        found["PlaybackStatus"] = GLib.Variant("s", status)
        found["Rate"] = GLib.Variant("d", rate)
        found["MinimumRate"] = GLib.Variant("d", min(1.0, rate))
        found["MaximumRate"] = GLib.Variant("d", max(1.0, rate))
        found["Metadata"] = GLib.Variant("a{sv}", self._metadata(state))
        return found

    def _metadata(self, state: State) -> dict[str, GLib.Variant]:
        found = {"mpris:trackid": GLib.Variant("o", self._track_path())}
        if title := one_line(state.title, WORDS_AT_MOST):
            found["xesam:title"] = GLib.Variant("s", title)
        if artist := one_line(state.artist, WORDS_AT_MOST):
            found["xesam:artist"] = GLib.Variant("as", [artist])
        if album := one_line(state.album, WORDS_AT_MOST):
            found["xesam:album"] = GLib.Variant("s", album)
        if state.duration:
            found["mpris:length"] = GLib.Variant("x", state.duration * 1000)
        if self.file:
            found["mpris:artUrl"] = GLib.Variant("s", self.file.as_uri())
        return found

    def _track_path(self) -> str:
        return f"/org/kitedroid/track/{self.track}" if self.state else NO_TRACK

    def _get(self, _bus, _sender, _path, interface: str, name: str) -> GLib.Variant | None:
        if interface == ROOT:
            return {
                "CanQuit": GLib.Variant("b", False),
                "CanRaise": GLib.Variant("b", True),
                "HasTrackList": GLib.Variant("b", False),
                "Identity": GLib.Variant("s", self.label),
                "DesktopEntry": GLib.Variant("s", icons.name_of(self.app)),
                "SupportedUriSchemes": GLib.Variant("as", []),
                "SupportedMimeTypes": GLib.Variant("as", []),
            }.get(name)
        if name == "Position":
            return GLib.Variant("x", self.position() * 1000)
        if name == "CanControl":
            return GLib.Variant("b", True)
        if name == "Volume":
            # The loudness of an app that plays here is the desktop's to set.
            return GLib.Variant("d", 1.0)
        return self._changing().get(name)

    def _set(self, *_words: object) -> bool:
        """Only the volume can be set, and setting it does nothing."""
        return True

    # --- what is asked of it ---

    def _called(self, _bus, _sender, _path, interface: str, method: str, words, invocation) -> None:
        self._asked(interface, method, words.unpack())
        invocation.return_value(None)

    def _asked(self, interface: str, method: str, words: tuple) -> None:
        state = self.state
        if not state:
            return
        if interface == ROOT:
            if method == "Raise":
                self.command("raise", 0)
            return
        if method == "PlayPause":
            method = "Pause" if state.status == "playing" else "Play"
        if method in ("Next", "Previous", "Play", "Pause", "Stop"):
            if method.lower() in state.can:
                self.command(method.lower(), 0)
            return
        if "seek" not in state.can:
            return
        # Any program of the person's may send these numbers.
        if method == "Seek":
            target = self.position() + words[0] // 1000
            self.command("seek", max(0, min(target, state.duration or 10**12)))
        elif method == "SetPosition":
            track, target = words[0], words[1] // 1000
            if track == self._track_path() and 0 <= target <= (state.duration or 10**12):
                self.command("seek", target)
