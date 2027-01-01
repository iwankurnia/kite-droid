"""A program on the private bus that looks at and presses a player: `python3 mpris_client.py names`,
`... get NAME`, `... call NAME METHOD [SIGNATURE JSON]`. It prints JSON."""

import json
import sys

from gi.repository import Gio, GLib

PATH = "/org/mpris/MediaPlayer2"
bus = Gio.bus_get_sync(Gio.BusType.SESSION)


def call(name: str, path: str, interface: str, method: str, words: GLib.Variant | None) -> tuple:
    found = bus.call_sync(name, path, interface, method, words, None, Gio.DBusCallFlags.NONE, 5000, None)
    return found.unpack()


what, *rest = sys.argv[1:]
if what == "names":
    names = call("org.freedesktop.DBus", "/", "org.freedesktop.DBus", "ListNames", None)[0]
    print(json.dumps([one for one in names if one.startswith("org.mpris.")]))
elif what == "get":
    found = {}
    for interface in ("org.mpris.MediaPlayer2", "org.mpris.MediaPlayer2.Player"):
        words = GLib.Variant("(s)", (interface,))
        found |= call(rest[0], PATH, "org.freedesktop.DBus.Properties", "GetAll", words)[0]
    print(json.dumps(found))
else:
    name, method, *more = rest
    interface = "org.mpris.MediaPlayer2" + ("" if method in ("Raise", "Quit") else ".Player")
    words = GLib.Variant(more[0], tuple(json.loads(more[1]))) if more else None
    call(name, PATH, interface, method, words)
