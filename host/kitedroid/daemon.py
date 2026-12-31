"""`kite-droidd`: one helper on the desktop's side, with a window for each app.

    python3 -m kitedroid.daemon --app SOCKET APP_ID TITLE [--app ...]

For each app it listens on SOCKET before the app starts, so the socket itself says who is asking
(docs/PROTOCOL.md). It ends when every app has gone.
"""

import argparse
import locale
import os
import socket
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
# Without it a window's surface is only a GdkToplevel to Python, with no way to name it (T94).
gi.require_version("GdkWayland", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import GLib, Gtk

from . import messages
from .connection import Connection
from .messages import BadMessage, Hello, Message, UnknownRequest
from .theme import Theme
from .window import AppWindow


class App:
    """One app's socket, connection and window."""

    def __init__(self, path: str, app_id: str, title: str, theme: Theme, gone) -> None:
        self.theme = theme
        self.path, self.app_id, self.title, self.gone = path, app_id, title, gone
        self.connection: Connection | None = None
        self.window: AppWindow | None = None
        self.listening = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.listening.bind(path)
        self.listening.listen(1)
        self.accepting = GLib.unix_fd_add_full(
            GLib.PRIORITY_DEFAULT, self.listening.fileno(), GLib.IOCondition.IN, self._accept
        )

    def _accept(self, *_: object) -> bool:
        link, _address = self.listening.accept()
        self.connection = Connection(link, self._take, self._closed)
        # One connection for each app: nobody else gets in.
        self.listening.close()
        os.unlink(self.path)
        return False

    def _take(self, message: Message) -> None:
        if isinstance(message, Hello):
            if self.window:
                raise BadMessage("hello twice")
            self.window = AppWindow(
                self.app_id,
                self.title,
                self.connection.send,
                self._shut,
                self.connection.close,
                self.theme,
            )
            self.window.about(lambda state: self._welcome(message, state))
        elif not self.window:
            raise BadMessage("something before hello")
        elif isinstance(message, UnknownRequest):
            self.connection.send({"id": message.id, "ok": False, "why": "unknown", "errno": 0})
        else:
            self.window.take(message)

    def _welcome(self, hello: Hello, state: dict) -> None:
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

    def _shut(self) -> None:
        self.connection.close("the window was closed")

    def _closed(self, why: str) -> None:
        print(f"kite-droidd: {self.app_id}: {why}", file=sys.stderr, flush=True)
        if self.window:
            self.window.destroy()
        self.gone(self)


def main() -> int:
    parser = argparse.ArgumentParser(prog="kite-droidd", description=__doc__)
    parser.add_argument(
        "--app", nargs=3, action="append", required=True, metavar=("SOCKET", "APP_ID", "TITLE")
    )
    arguments = parser.parse_args()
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
