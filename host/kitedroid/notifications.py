"""Apps' notifications, shown by the desktop's own notification service.

Everything here comes from an app and is hostile: text is cut and cleaned, markup is escaped, pictures are
plain pixels that nothing decodes, and an app's key names only its own. The app's process does not limit
itself; this side does. The records outlive the app's process, so that a press still means something."""

import sys
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from gi.repository import Gio, GLib

from . import icons, life

# Per app: how many go to the desktop in a second, and how many are there at once (Android refuses more).
A_SECOND = 10
OPEN_AT_MOST = 24
TITLE_AT_MOST = 200
TEXT_AT_MOST = 1000
LABEL_AT_MOST = 40
BUTTONS_AT_MOST = 3
REPLY_AT_MOST = 1000
TOKEN_AT_MOST = 512
# The key of our own line about an app: a tuple, as no key an app sends can be one.
OURS = ("ours",)
NAME = "org.freedesktop.Notifications"
PATH = "/org/freedesktop/Notifications"


@dataclass(frozen=True)
class Button:
    label: str
    # Its press opens a screen of the app's; it takes a reply.
    screen: bool = False
    reply: bool = False
    # What it means, for an app that has been ended since: only ever handed back to the same app.
    blob: str = ""


@dataclass(frozen=True)
class Note:
    title: str
    text: str
    channel: str = ""
    quiet: bool = False
    # A foreground service's: there as long as the service is.
    service: bool = False
    group: str = ""
    summary: bool = False
    progress: int | None = None
    screen: bool = True
    blob: str = ""
    buttons: tuple[Button, ...] = ()
    # Width, height and the pixels, red green blue alpha.
    picture: tuple[int, int, bytes] | None = None
    # Said by us about the app, and shown whether or not the app may notify.
    ours: bool = False


@dataclass
class _Record:
    note: Note
    label: str
    number: int = 0
    sending: bool = False
    # Changed since what the desktop was last given.
    waiting: bool = True
    token: str = ""


@dataclass
class _App:
    records: dict[str, _Record] = field(default_factory=dict)
    sent: deque[float] = field(default_factory=deque)
    timer: Callable[[], None] | None = None


class Desktop:
    """The notification service of the session bus."""

    def __init__(self) -> None:
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.capabilities: frozenset[str] = frozenset()
        self.watches: list[int] = []
        try:
            found = self._call("GetCapabilities", None, "(as)")
            self.capabilities = frozenset(found.unpack()[0])
        except GLib.Error as error:
            print(f"kite-droidd: no notification service answers: {error.message}", file=sys.stderr)

    def _call(self, method: str, words, reply: str | None):
        kind = GLib.VariantType(reply) if reply else None
        return self.bus.call_sync(NAME, PATH, NAME, method, words, kind, Gio.DBusCallFlags.NONE, 2000, None)

    def listen(self, signal: Callable[[str, tuple], None]) -> None:
        """Also told "Gone" when the service ends: what it showed went with it."""
        none = Gio.DBusSignalFlags.NONE
        said = lambda *got: signal(got[4], got[5].unpack())
        gone = lambda *got: got[5].unpack()[1] and signal("Gone", (0,))
        bus = "org.freedesktop.DBus"
        self.watches = [
            self.bus.signal_subscribe(NAME, NAME, None, PATH, None, none, said),
            self.bus.signal_subscribe(bus, bus, "NameOwnerChanged", None, NAME, none, gone),
        ]

    def end(self) -> None:
        for watch in self.watches:
            self.bus.signal_unsubscribe(watch)
        self.watches.clear()

    def notify(self, words: tuple, done: Callable[[int], None]) -> None:
        """`done` gets the notification's number, or 0 where the desktop would not show it."""

        def answered(bus, result) -> None:
            try:
                done(bus.call_finish(result).unpack()[0])
            except GLib.Error as error:
                print(f"kite-droidd: a notification was not shown: {error.message}", file=sys.stderr)
                done(0)

        self.bus.call(
            NAME,
            PATH,
            NAME,
            "Notify",
            GLib.Variant("(susssasa{sv}i)", words),
            GLib.VariantType("(u)"),
            Gio.DBusCallFlags.NONE,
            10_000,
            None,
            answered,
        )

    def close(self, number: int) -> None:
        # Not waited for: a service that hangs must not hold up every app.
        words = GLib.Variant("(u)", (number,))
        self.bus.call(
            NAME, PATH, NAME, "CloseNotification", words, None, Gio.DBusCallFlags.NONE, 2000, None, None
        )

    def flush(self) -> None:
        """For a helper that ends next: what was asked for is on its way."""
        try:
            self.bus.flush_sync(None)
        except GLib.Error as error:
            print(f"kite-droidd: notifications may be left behind: {error.message}", file=sys.stderr)


def one_line(text: str, most: int) -> str:
    return life.clean(text.replace("\n", " "), 1)[:most]


class Notes:
    def __init__(
        self,
        desktop: Callable[[], Desktop],
        pressed: Callable[[str, str, str, str, Note, str], None],
        clock: Callable[[], float],
        timer: Callable[[float, Callable[[], None]], Callable[[], None]],
        changed: Callable[[bool], None] = lambda _: None,
    ) -> None:
        """`desktop` is asked for at the first notification. `pressed(app, key, which, reply, note, token)`:
        `which` is "default" or a button's number. `timer(seconds, then)` gives what ends it.
        `changed(all_gone)` is called when the desktop has closed one, or all with its service's end."""
        self.desktop, self.pressed, self.clock, self.timer = desktop, pressed, clock, timer
        self.changed = changed
        self.server: Desktop | None = None
        self.apps: dict[str, _App] = {}
        self.by_number: dict[int, tuple[str, str]] = {}

    def any(self) -> bool:
        return any(app.records for app in self.apps.values())

    def has_service(self, app: str) -> bool:
        """Is a foreground service of the app's own on the screen?"""
        held = self.apps.get(app)
        return bool(held) and any(r.note.service and not r.note.ours for r in held.records.values())

    def post(self, app: str, label: str, key: str, note: Note) -> None:
        held = self.apps.setdefault(app, _App())
        record = held.records.get(key)
        if record is None:
            if len(held.records) >= OPEN_AT_MOST and not note.ours:
                return
            record = held.records[key] = _Record(note, label)
        record.note, record.waiting = note, True
        self._flush(app)

    def cancel(self, app: str, key: str) -> None:
        held = self.apps.get(app)
        if held and (record := held.records.pop(key, None)):
            self._close(record)
            self._flush(app)

    def cancel_all(self, app: str, which: Callable[[Note], bool] = lambda _: True) -> None:
        if held := self.apps.get(app):
            for key in [key for key, record in held.records.items() if which(record.note)]:
                self.cancel(app, key)

    def close_all(self) -> None:
        for app in list(self.apps):
            self.cancel_all(app)
        if self.server:
            self.server.flush()

    def _close(self, record: _Record) -> None:
        if record.number:
            self.by_number.pop(record.number, None)
            self.server.close(record.number)
            record.number = 0

    # --- to the desktop ---

    def _hidden(self, held: _App, record: _Record) -> bool:
        """A group's summary is not shown beside what it sums up: the desktop has no groups."""
        note = record.note
        return note.summary and any(
            not other.note.summary and other.note.group == note.group for other in held.records.values()
        )

    def _flush(self, app: str) -> None:
        held = self.apps[app]
        for record in held.records.values():
            if self._hidden(held, record):
                self._close(record)
                record.waiting = True
        now = self.clock()
        while held.sent and now - held.sent[0] >= 1:
            held.sent.popleft()
        for key, record in list(held.records.items()):
            if not record.waiting or record.sending or self._hidden(held, record):
                continue
            if len(held.sent) >= A_SECOND:
                # The latest of each is kept and goes once there is room again.
                if not held.timer:
                    held.timer = self.timer(1 - (now - held.sent[0]), lambda: self._later(app))
                return
            held.sent.append(now)
            self._send(app, key, record)

    def _later(self, app: str) -> None:
        self.apps[app].timer = None
        self._flush(app)

    def _send(self, app: str, key: str, record: _Record) -> None:
        if self.server is None:
            try:
                self.server = self.desktop()
            except GLib.Error as error:
                print(f"kite-droidd: no session bus for notifications: {error.message}", file=sys.stderr)
                del self.apps[app].records[key]
                return
            self.server.listen(self._signal)
        server = self.server
        record.sending, record.waiting = True, False

        def done(number: int) -> None:
            record.sending = False
            held = self.apps[app]
            if held.records.get(key) is not record:
                # Withdrawn while it was on its way.
                if number:
                    server.close(number)
                return
            if not number:
                del held.records[key]
                return
            self.by_number.pop(record.number, None)
            record.number = number
            self.by_number[number] = (app, key)
            self._flush(app)

        server.notify(self._words(app, record), done)

    def _words(self, app: str, record: _Record) -> tuple:
        note, caps = record.note, self.server.capabilities
        body = life.clean(note.text, 8)[:TEXT_AT_MOST]
        if "body-markup" in caps:
            body = GLib.markup_escape_text(body)
        actions = ["default", "Open"] if note.blob or note.screen else []
        replying = False
        for number, button in enumerate(note.buttons[:BUTTONS_AT_MOST]):
            name = f"b{number}"
            if button.reply and "inline-reply" in caps and not replying:
                name, replying = "inline-reply", True
            actions += [name, one_line(button.label, LABEL_AT_MOST) or "…"]
        icon = icons.name_of(app)
        hints = {
            "desktop-entry": GLib.Variant("s", icon),
            "urgency": GLib.Variant("y", 0 if note.quiet or note.service else 1),
        }
        if note.quiet or note.service:
            hints["suppress-sound"] = GLib.Variant("b", True)
        if note.service:
            hints["resident"] = GLib.Variant("b", True)
        if note.progress is not None:
            hints["value"] = GLib.Variant("i", max(0, min(100, note.progress)))
        if note.picture:
            width, height, pixels = note.picture
            data = (width, height, 4 * width, True, 8, 4, pixels)
            hints["image-data"] = GLib.Variant("(iiibiiay)", data)
        # The app's name is our record of it, never what the notification says of itself.
        return (
            one_line(record.label, TITLE_AT_MOST) or app,
            record.number,
            icon,
            one_line(note.title, TITLE_AT_MOST) or one_line(record.label, TITLE_AT_MOST),
            body,
            actions,
            hints,
            0 if note.service or note.progress is not None else -1,
        )

    # --- from the desktop ---

    def _gone(self) -> None:
        """The desktop's service has ended, and a new one knows nothing of these."""
        self.server.end()
        self.server = None
        self.by_number.clear()
        for held in self.apps.values():
            held.records.clear()
        self.changed(True)

    def _signal(self, name: str, words: tuple) -> None:
        if name == "Gone":
            self._gone()
            return
        found = self.by_number.get(words[0])
        if not found:
            # Another program's, or one of ours that is gone.
            return
        app, key = found
        record = self.apps[app].records[key]
        if name == "ActivationToken":
            record.token = str(words[1])[:TOKEN_AT_MOST]
        elif name == "NotificationClosed":
            del self.by_number[words[0]]
            del self.apps[app].records[key]
            # A group's summary may have its turn now.
            self._flush(app)
            self.changed(False)
        elif name == "ActionInvoked":
            action = words[1]
            which = "default" if action == "default" else None
            for number in range(len(record.note.buttons[:BUTTONS_AT_MOST])):
                if action == f"b{number}":
                    which = str(number)
            # "inline-reply" comes with its words, as NotificationReplied.
            if which is not None:
                self.pressed(app, key, which, "", record.note, record.token)
        elif name == "NotificationReplied":
            for number, button in enumerate(record.note.buttons[:BUTTONS_AT_MOST]):
                if button.reply:
                    reply = life.clean(str(words[1]), 8)[:REPLY_AT_MOST]
                    self.pressed(app, key, str(number), reply, record.note, record.token)
                    return
