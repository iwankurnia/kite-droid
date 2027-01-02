"""Questions to the desktop's portal, whose answers come later. Each app has a bus connection of its own,
registered under its desktop entry's name, so that the desktop knows which app asks (T30).

All of it is asynchronous on the main loop: a portal that hangs holds nothing up.
"""

import os
import secrets
from collections.abc import Callable

from gi.repository import Gio, GLib

NAME = "org.freedesktop.portal.Desktop"
PATH = "/org/freedesktop/portal/desktop"
CHOOSER = "org.freedesktop.portal.FileChooser"
OPEN_URI = "org.freedesktop.portal.OpenURI"
EMAIL = "org.freedesktop.portal.Email"
SCREEN_CAST = "org.freedesktop.portal.ScreenCast"
SESSION = "org.freedesktop.portal.Session"
# ScreenCast's words: what may be picked (a monitor or a window), and a cursor that is part of the picture.
MONITOR_OR_WINDOW = 1 | 2
CURSOR_IN_PICTURE = 2
# How long the portal has to take a request. The person's answer to it may take as long as it likes.
CALL_SECONDS = 30
MISSING = "there is no file window on this desktop (install xdg-desktop-portal and one of its back ends)"


class _Request:
    def __init__(self, portal: "Portal", done: Callable[[int, dict, str], None]) -> None:
        self.portal, self.done = portal, done
        self.over = False
        self.handle = ""
        self.subscriptions: list[int] = []

    def watch(
        self, sender: str | None, interface: str, member: str, path: str, first: str | None, call
    ) -> None:
        bus = self.portal.bus
        flags = Gio.DBusSignalFlags.NONE
        self.subscriptions.append(bus.signal_subscribe(sender, interface, member, path, first, flags, call))

    def _end(self) -> bool:
        if self.over:
            return False
        self.over = True
        self.portal.requests.discard(self)
        for one in self.subscriptions:
            self.portal.bus.signal_unsubscribe(one)
        self.subscriptions.clear()
        return True

    def finish(self, code: int = 2, results: dict | None = None, problem: str = "") -> None:
        if self._end():
            self.done(code, results or {}, problem)

    def withdraw(self) -> None:
        """Takes the window away; `done` is not called."""
        if self._end() and self.handle:
            self.portal.close_request(self.handle)


class Cast:
    """One share of the screen: a session of the portal's, from the question until it is closed."""

    def __init__(self, portal: "Portal", closed: Callable[[], None]) -> None:
        self.portal, self.closed = portal, closed
        self.over = False
        self.session = ""
        self.step: _Request | None = None
        self.watch = 0
        # The connection to PipeWire that sees what was picked and nothing else, and its number there.
        self.pipewire = -1
        self.node = 0

    def close(self) -> None:
        """Ends the session, and takes away a question that is open. May be called again."""
        if self.over:
            return
        self.over = True
        if self.step:
            self.step.withdraw()
        bus = self.portal.bus
        if self.watch:
            bus.signal_unsubscribe(self.watch)
        if self.session and bus and not bus.is_closed():
            self.portal._call(self.session, SESSION, "Close", None, None, lambda *_: None)
        if self.pipewire >= 0:
            os.close(self.pipewire)
            self.pipewire = -1

    def take_pipewire(self) -> int:
        """The connection, which is the caller's from here on."""
        handle, self.pipewire = self.pipewire, -1
        return handle

    def begin(self, parent: str, done: Callable[["Cast | None", str], None]) -> None:
        def fail(problem: str) -> None:
            self.close()
            done(None, problem)

        def ask(method: str, params: Callable[[str], GLib.Variant], then: Callable[[dict], None]) -> None:
            def answered(code: int, results: dict, problem: str) -> None:
                self.step = None
                if problem or code not in (0, 1):
                    fail(problem or "the desktop could not share the screen")
                elif code == 1:
                    fail("")
                else:
                    then(results)

            self.step = _Request(self.portal, answered)
            self.portal.requests.add(self.step)
            self.portal._send(self.step, SCREEN_CAST, method, params)

        def created(results: dict) -> None:
            self.session = results.get("session_handle", "")
            if not self.session:
                fail("the desktop's answer was not understood")
                return
            # The desktop may end the session at any time from now on.
            flags = Gio.DBusSignalFlags.NONE
            self.watch = self.portal.bus.signal_subscribe(
                NAME, SESSION, "Closed", self.session, None, flags, lambda *_: self._closed()
            )
            # No restore token and no persisting: the next share is asked about again.
            ask("SelectSources", lambda token: self._words("(oa{sv})", (), token, sources), selected)

        sources = {"types": GLib.Variant("u", MONITOR_OR_WINDOW), "multiple": GLib.Variant("b", False)}

        def selected(_: dict) -> None:
            ask("Start", lambda token: self._words("(osa{sv})", (parent,), token, {}), started)

        def started(results: dict) -> None:
            streams = results.get("streams")
            if not streams:
                fail("")
                return
            self.node = streams[0][0]
            params = GLib.Variant("(oa{sv})", (self.session, {}))
            flags = Gio.DBusCallFlags.NONE
            kind = GLib.VariantType("(h)")
            self.portal.bus.call_with_unix_fd_list(
                NAME,
                PATH,
                SCREEN_CAST,
                "OpenPipeWireRemote",
                params,
                kind,
                flags,
                CALL_SECONDS * 1000,
                None,
                None,
                opened,
            )

        def opened(bus: Gio.DBusConnection, result: Gio.AsyncResult) -> None:
            try:
                given, files = bus.call_with_unix_fd_list_finish(result)
                handle = files.get(given.unpack()[0])
            except GLib.Error as error:
                if not self.over:
                    fail(f"the desktop gave no pictures: {error.message}")
                return
            if self.over:
                os.close(handle)
                return
            self.pipewire = handle
            done(self, "")

        def connected(problem: str) -> None:
            if self.over:
                return
            if problem:
                fail(problem)
                return
            token = GLib.Variant("s", f"kd{secrets.token_hex(8)}")

            def params(request_token: str) -> GLib.Variant:
                options = {"handle_token": GLib.Variant("s", request_token), "session_handle_token": token}
                return GLib.Variant("(a{sv})", (options,))

            ask("CreateSession", params, created)

        self.portal._connected(connected)

    def _words(self, kind: str, between: tuple, token: str, options: dict) -> GLib.Variant:
        options = options | {"handle_token": GLib.Variant("s", token)}
        return GLib.Variant(kind, (self.session, *between, options))

    def _closed(self) -> None:
        if not self.over:
            self.session = ""
            self.close()
            self.closed()


class Portal:
    def __init__(self, app_id: str, address: str | None = None) -> None:
        """`address` is the session bus's, where it is not the one of this program."""
        self.app_id, self.address = app_id, address
        self.bus: Gio.DBusConnection | None = None
        self.closed = False
        self.requests: set[_Request] = set()

    # --- the connection ---

    def _connected(self, then: Callable[[str], None]) -> None:
        """Calls `then` once there is a registered connection, with what went wrong or ""."""
        if self.bus and not self.bus.is_closed():
            then("")
            return

        def opened(_: object, result: Gio.AsyncResult) -> None:
            try:
                bus = Gio.DBusConnection.new_for_address_finish(result)
            except GLib.Error as error:
                then(f"the session bus cannot be reached: {error.message}")
                return
            bus.set_exit_on_close(False)
            if self.closed:
                bus.close(None, None)
                return
            self.bus = bus
            self._register(then)

        try:
            address = self.address or Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION)
        except GLib.Error as error:
            then(f"there is no session bus: {error.message}")
            return
        flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
        Gio.DBusConnection.new_for_address(address, flags, None, None, opened)

    def _call(self, path, interface, method, params, reply, done: Callable[[object, str], None]) -> None:
        def answered(bus: Gio.DBusConnection, result: Gio.AsyncResult) -> None:
            try:
                given = bus.call_finish(result)
            except GLib.Error as error:
                done(None, error.message)
            else:
                done(given.unpack(), "")

        kind = GLib.VariantType(reply) if reply else None
        flags = Gio.DBusCallFlags.NONE
        self.bus.call(NAME, path, interface, method, params, kind, flags, CALL_SECONDS * 1000, None, answered)

    def _register(self, then: Callable[[str], None]) -> None:
        # Before any other call to the portal. Where there is no Registry (before 1.19), or the app has no
        # desktop entry, the app goes unnamed to the portal; the window's title still names it.
        params = GLib.Variant("(sa{sv})", (self.app_id, {}))
        self._call(
            PATH, "org.freedesktop.host.portal.Registry", "Register", params, None, lambda *_: then("")
        )

    # --- requests ---

    def file_chooser(
        self,
        method: str,
        parent: str,
        title: str,
        options: dict[str, GLib.Variant],
        needs: int,
        done: Callable[[int, dict, str], None],
    ) -> Callable[[], None]:
        """`done(code, results, problem)` hears the answer once: code 0 is chosen, 1 cancelled, 2 anything
        else; `problem` is set where no window could be had. Gives back what takes the window away."""
        request = _Request(self, done)
        self.requests.add(request)

        def versioned(given: object, error: str) -> None:
            if request.over:
                return
            if error:
                request.finish(problem=MISSING)
            elif given[0] < needs:
                request.finish(problem="this desktop's file window cannot choose folders")
            else:
                self._ask(request, method, parent, title, options)

        def connected(problem: str) -> None:
            if request.over:
                return
            if problem:
                request.finish(problem=problem)
                return
            params = GLib.Variant("(ss)", (CHOOSER, "version"))
            self._call(PATH, "org.freedesktop.DBus.Properties", "Get", params, "(v)", versioned)

        self._connected(connected)
        return request.withdraw

    # --- what is handed to other programs ---

    def open_uri(self, parent: str, uri: str, done: Callable[[str], None]) -> None:
        """`done(problem)` once the portal has taken the address; "" is no problem."""
        params = lambda: GLib.Variant("(ssa{sv})", (parent, uri, {}))
        self._tell(OPEN_URI, "OpenURI", params, "(o)", [], done)

    def open_file(self, parent: str, handle: int, done: Callable[[str], None]) -> None:
        """Opens the file with a program that the person chooses. `handle` stays the caller's."""
        params = lambda: GLib.Variant("(sha{sv})", (parent, 0, {"ask": GLib.Variant("b", True)}))
        self._tell(OPEN_URI, "OpenFile", params, "(o)", [handle], done)

    def compose_email(
        self, parent: str, subject: str, body: str, handles: list[int], done: Callable[[str], None]
    ) -> None:
        options = {"subject": GLib.Variant("s", subject), "body": GLib.Variant("s", body)}
        if handles:
            options["attachment_fds"] = GLib.Variant("ah", list(range(len(handles))))
        params = lambda: GLib.Variant("(sa{sv})", (parent, options))
        self._tell(EMAIL, "ComposeEmail", params, "(o)", handles, done)

    def _tell(self, interface, method, params, reply, handles, done) -> None:
        """A request whose outcome nobody waits for, with files beside it."""
        carried = Gio.UnixFDList.new()
        for handle in handles:
            carried.append(handle)  # a duplicate of its own

        def answered(bus: Gio.DBusConnection, result: Gio.AsyncResult) -> None:
            try:
                bus.call_with_unix_fd_list_finish(result)
            except GLib.Error as error:
                done(error.message)
            else:
                done("")

        def connected(problem: str) -> None:
            if problem:
                done(problem)
                return
            flags = Gio.DBusCallFlags.NONE
            kind = GLib.VariantType(reply)
            self.bus.call_with_unix_fd_list(
                NAME,
                PATH,
                interface,
                method,
                params(),
                kind,
                flags,
                CALL_SECONDS * 1000,
                carried,
                None,
                answered,
            )

        self._connected(connected)

    def _ask(self, request: _Request, method: str, parent: str, title: str, options: dict) -> None:
        params = lambda token: GLib.Variant(
            "(ssa{sv})", (parent, title, options | {"handle_token": GLib.Variant("s", token)})
        )
        self._send(request, CHOOSER, method, params)

    def _send(
        self, request: _Request, interface: str, method: str, params: Callable[[str], GLib.Variant]
    ) -> None:
        """A call whose answer comes later as a `Response`; `params` gets the token to name it with."""
        token = f"kd{secrets.token_hex(8)}"
        sender = self.bus.get_unique_name()[1:].replace(".", "_")
        expected = f"{PATH}/request/{sender}/{token}"

        def response(_bus, _sender, _path, _interface, _signal, given: GLib.Variant) -> None:
            if given.get_type_string() == "(ua{sv})":
                request.finish(*given.unpack())
            else:
                request.finish(problem="the desktop's answer was not understood")

        def owner_changed(*_: object) -> None:
            request.finish(problem="the desktop's portal ended while its window was open")

        def listen(path: str) -> None:
            request.watch(NAME, "org.freedesktop.portal.Request", "Response", path, None, response)

        def taken(given: object, error: str) -> None:
            if error:
                request.finish(problem=f"the desktop did not show its window: {error}")
                return
            if request.over:
                # Withdrawn before the portal had said where the request is.
                self.close_request(given[0])
                return
            request.handle = given[0]
            if request.handle != expected:
                listen(request.handle)

        # Before the call, or a quick answer is lost.
        listen(expected)
        request.watch(
            "org.freedesktop.DBus",
            "org.freedesktop.DBus",
            "NameOwnerChanged",
            "/org/freedesktop/DBus",
            NAME,
            owner_changed,
        )
        self._call(PATH, interface, method, params(token), "(o)", taken)

    # --- the screen ---

    def screen_cast(
        self,
        parent: str,
        done: Callable[["Cast | None", str], None],
        closed: Callable[[], None],
    ) -> Callable[[], None]:
        """The desktop's own question of what to share, asked anew each time. `done(cast, problem)` gets what
        the person picked, or None: with "" where they said no. `closed` is heard when the desktop ends the
        share later. Gives back what takes the question away; `done` is not called then."""
        cast = Cast(self, closed)
        cast.begin(parent, done)
        return cast.close

    def close_request(self, handle: str) -> None:
        if self.bus and not self.bus.is_closed():
            self._call(handle, "org.freedesktop.portal.Request", "Close", None, None, lambda *_: None)

    def close(self) -> None:
        self.closed = True
        for request in list(self.requests):
            request.withdraw()
        if self.bus and not self.bus.is_closed():
            # Once what is still to be sent is on its way.
            self.bus.flush(None, lambda bus, _: bus.close(None, None))
