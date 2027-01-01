"""Questions to the desktop's portal, whose answers come later. Each app has a bus connection of its own,
registered under its desktop entry's name, so that the desktop knows which app asks (T30).

All of it is asynchronous on the main loop: a portal that hangs holds nothing up.
"""

import secrets
from collections.abc import Callable

from gi.repository import Gio, GLib

NAME = "org.freedesktop.portal.Desktop"
PATH = "/org/freedesktop/portal/desktop"
CHOOSER = "org.freedesktop.portal.FileChooser"
OPEN_URI = "org.freedesktop.portal.OpenURI"
EMAIL = "org.freedesktop.portal.Email"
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
        token = f"kd{secrets.token_hex(8)}"
        sender = self.bus.get_unique_name()[1:].replace(".", "_")
        expected = f"{PATH}/request/{sender}/{token}"

        def response(_bus, _sender, _path, _interface, _signal, given: GLib.Variant) -> None:
            if given.get_type_string() == "(ua{sv})":
                request.finish(*given.unpack())
            else:
                request.finish(problem="the desktop's answer was not understood")

        def owner_changed(*_: object) -> None:
            request.finish(problem="the desktop's portal ended while the file window was open")

        def listen(path: str) -> None:
            request.watch(NAME, "org.freedesktop.portal.Request", "Response", path, None, response)

        def taken(given: object, error: str) -> None:
            if error:
                request.finish(problem=f"the desktop did not show its file window: {error}")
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
        params = GLib.Variant(
            "(ssa{sv})", (parent, title, options | {"handle_token": GLib.Variant("s", token)})
        )
        self._call(PATH, CHOOSER, method, params, "(o)", taken)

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
