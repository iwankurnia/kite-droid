"""Text for the app: the desktop's input method, told when a field has the focus and where its cursor is.

What is typed goes to the app and nowhere else: nothing here logs it, and for a password the desktop is told
so, which keeps it from offering or learning words.
"""

from collections.abc import Callable

from gi.repository import Gdk, Gtk

from .messages import TextInput

PURPOSES = {
    "text": Gtk.InputPurpose.FREE_FORM,
    "number": Gtk.InputPurpose.NUMBER,
    "phone": Gtk.InputPurpose.PHONE,
    "uri": Gtk.InputPurpose.URL,
    "email": Gtk.InputPurpose.EMAIL,
    "password": Gtk.InputPurpose.PASSWORD,
    "pin": Gtk.InputPurpose.PIN,
}
SECRET = ("password", "pin")


class Entry:
    def __init__(
        self,
        widget: Gtk.Widget,
        place: Callable[[float, float], tuple[float, float]],
        send: Callable[[dict], None],
    ):
        """`place` turns a point of the app's into one of the widget's."""
        self.widget, self.place, self.send = widget, place, send
        self.wanted = False
        self.context = Gtk.IMMulticontext()
        self.context.set_client_widget(widget)
        self.context.connect("commit", lambda _, text: self.send({"ev": "text", "text": text}))
        self.context.connect("preedit-changed", self._composing)
        focus = Gtk.EventControllerFocus()
        focus.connect("enter", lambda _: self.wanted and self.context.focus_in())
        focus.connect("leave", lambda _: self.context.focus_out())
        widget.add_controller(focus)

    def field(self, message: TextInput) -> None:
        if not message.on:
            if self.wanted:
                self.wanted = False
                self.context.reset()
                self.context.focus_out()
            return
        hints = Gtk.InputHints.NONE
        if message.kind in SECRET:
            hints = Gtk.InputHints.NO_SPELLCHECK | Gtk.InputHints.PRIVATE
        self.context.set_property("input-purpose", PURPOSES[message.kind])
        self.context.set_property("input-hints", hints)
        x, y = self.place(message.x, message.y)
        _, below = self.place(message.x, message.y + message.h)
        where = Gdk.Rectangle()
        where.x, where.y, where.width, where.height = round(x), round(y), 1, max(1, round(below - y))
        self.context.set_cursor_location(where)
        if not self.wanted:
            self.wanted = True
            if self.widget.has_focus():
                self.context.focus_in()

    def _composing(self, context: Gtk.IMContext) -> None:
        text, _, cursor = context.get_preedit_string()
        self.send({"ev": "compose", "text": text, "cursor": cursor})
