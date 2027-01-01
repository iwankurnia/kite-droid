"""The share window: kite-droid's own, so the app that shares cannot press it. It offers the installed apps
that take what is shared, and the desktop's clipboard, folders and mail. One at a time, whatever the number
of apps."""

from collections.abc import Callable

from gi.repository import Gdk, Gio, GLib, GObject, Gtk

from .life import clean
from .outward import Shared

# How long the buttons cannot be pressed: a press or a key meant for the app must not choose.
WAIT_MS = 1000
PREVIEW_AT_MOST = 200

_open: list["Window"] = []


def sharing_now() -> bool:
    """Is a share window open?"""
    return bool(_open)


class Window:
    def __init__(
        self,
        label: str,
        shared: Shared,
        targets: list[tuple[str, str]],
        deliver: Callable[[str], None],
        save: Callable[[], None],
        email: Callable[[], None],
    ) -> None:
        """`targets` are the apps that take it, by id and name."""
        self.shared = shared
        self.window = Gtk.Window(title=f"Share from {label}", default_width=340, resizable=False)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{side}")(18)
        what = ", ".join(path.name for path, _ in shared.files) or shared.text
        head = Gtk.Label(label=f"Share from the Android app {label}", wrap=True, xalign=0)
        head.add_css_class("title-4")
        box.append(head)
        box.append(Gtk.Label(label=clean(what, 3)[:PREVIEW_AT_MOST], wrap=True, xalign=0, max_width_chars=36))
        self.buttons: list[Gtk.Button] = []
        offered = [(name, lambda app=app: deliver(app)) for app, name in targets]
        offered.append(("Copy", self._copy))
        if shared.files:
            offered.append(("Save to a folder", save))
        offered.append(("E-mail", email))
        cancel = ("Cancel", lambda: None)
        for words, then in [*offered, cancel]:
            button = Gtk.Button(label=words, sensitive=False)
            button.connect("clicked", lambda _, then=then: (self.close(), then()))
            box.append(button)
            self.buttons.append(button)
        scrolled = Gtk.ScrolledWindow(child=box, propagate_natural_height=True, max_content_height=600)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.window.set_child(scrolled)
        self.window.connect("close-request", lambda _: self.close() or True)
        self.waiting = GLib.timeout_add(WAIT_MS, self._ready)
        _open.append(self)
        self.window.present()

    @staticmethod
    def is_open() -> bool:
        return bool(_open)

    def _ready(self) -> bool:
        self.waiting = 0
        for button in self.buttons:
            button.set_sensitive(True)
        # Cancel has the focus: a key that was meant for something else chooses nothing.
        self.buttons[-1].grab_focus()
        return False

    def _copy(self) -> None:
        clipboard = Gdk.Display.get_default().get_clipboard()
        if self.shared.files:
            files = [Gio.File.new_for_path(str(path)) for path, _ in self.shared.files]
            value = GObject.Value(Gdk.FileList, Gdk.FileList.new_from_list(files))
            clipboard.set_content(Gdk.ContentProvider.new_for_value(value))
        else:
            clipboard.set(self.shared.text)

    def close(self) -> None:
        if self in _open:
            _open.remove(self)
            if self.waiting:
                GLib.source_remove(self.waiting)
                self.waiting = 0
            self.window.destroy()
