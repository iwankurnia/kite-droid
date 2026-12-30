"""A small GTK 4 window for the desktop's own tests. It shows in large letters what was done to it."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gtk

STYLE = b"label, entry, button { font-size: 32px; }"


def activate(app: Gtk.Application) -> None:
    window = Gtk.ApplicationWindow(application=app, title="Desk check")
    style = Gtk.CssProvider()
    style.load_from_data(STYLE)
    Gtk.StyleContext.add_provider_for_display(
        Gdk.Display.get_default(), style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )
    entry = Gtk.Entry()
    said = Gtk.Label(label="Nothing yet")
    entry.connect("changed", lambda *_: said.set_label(f"You wrote {entry.get_text()}"))
    button = Gtk.Button(label="Allow")
    button.connect("clicked", lambda *_: said.set_label("The button was pressed"))
    handle = Gtk.Label(label="Pull me", height_request=200)
    pull = Gtk.GestureDrag()
    # Told once, at the end, with how far it went.
    pull.connect("drag-end", lambda _, x, y: said.set_label(f"Pulled {round(x / 100)} hundred to the right"))
    handle.add_controller(pull)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=30)
    for widget in (entry, said, button, handle):
        box.append(widget)
    window.set_child(box)
    window.present()
    entry.grab_focus()


application = Gtk.Application(application_id="org.kitedroid.DeskCheck")
application.connect("activate", activate)
application.run()
