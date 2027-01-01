"""A made-up notification service for the private bus: it writes down what it is asked, and is told by the
test what the person does. `python3 notify_service.py LOG`."""

import json
import sys

from gi.repository import Gio, GLib

NAME = "org.freedesktop.Notifications"
PATH = "/org/freedesktop/Notifications"
API = """<node><interface name="org.freedesktop.Notifications">
<method name="GetCapabilities"><arg type="as" direction="out"/></method>
<method name="Notify"><arg type="s" direction="in"/><arg type="u" direction="in"/>
<arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/>
<arg type="as" direction="in"/><arg type="a{sv}" direction="in"/><arg type="i" direction="in"/>
<arg type="u" direction="out"/></method>
<method name="CloseNotification"><arg type="u" direction="in"/></method>
<method name="Press"><arg type="u" direction="in"/><arg type="s" direction="in"/></method>
<method name="Reply"><arg type="u" direction="in"/><arg type="s" direction="in"/></method>
</interface></node>"""


class Service:
    def __init__(self, log: str) -> None:
        self.log, self.last = log, 0
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.bus.register_object(PATH, Gio.DBusNodeInfo.new_for_xml(API).interfaces[0], self.asked)
        Gio.bus_own_name_on_connection(self.bus, NAME, Gio.BusNameOwnerFlags.NONE)

    def write(self, **words: object) -> None:
        with open(self.log, "a", encoding="utf-8") as log:
            log.write(json.dumps(words) + "\n")

    def emit(self, signal: str, words: GLib.Variant) -> None:
        self.bus.emit_signal(None, PATH, NAME, signal, words)

    def asked(self, _bus, _sender, _path, _interface, method, words, invocation) -> None:
        answer = None
        if method == "GetCapabilities":
            answer = GLib.Variant("(as)", (["actions", "body", "body-markup", "inline-reply"],))
        elif method == "Notify":
            app, replaces, _icon, title, body, actions, _hints, _time = words.unpack()
            hints = words.get_child_value(6).unpack()
            if not replaces:
                self.last += 1
            number = replaces or self.last
            picture = hints.pop("image-data", None)
            self.write(
                number=number,
                app=app,
                title=title,
                body=body,
                actions=actions,
                hints=hints,
                picture=picture and list(picture[:2]) + [len(picture[6])],
            )
            answer = GLib.Variant("(u)", (number,))
        elif method == "CloseNotification":
            self.write(closed=words.unpack()[0])
        elif method == "Press":
            self.emit("ActionInvoked", words)
        else:
            self.emit("NotificationReplied", words)
        invocation.return_value(answer)


service = Service(sys.argv[1])
GLib.MainLoop().run()
