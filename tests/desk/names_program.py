"""Builds an app's settings window and prints, as JSON, what a screen reader would call each thing that the
keyboard can reach: words where it has them, and null where it has none. Runs on the hidden desktop."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "host"))

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("GdkWayland", "4.0")
from gi.repository import GLib, Gtk
from kitedroid.library import Library
from kitedroid.ui.app_settings import AppSettings


def names(widget: Gtk.Widget) -> list[str | None]:
    found = []
    if isinstance(widget, Gtk.Button | Gtk.Switch):
        given = Gtk.test_accessible_has_property(widget, Gtk.AccessibleProperty.LABEL)
        words = widget.get_label() if isinstance(widget, Gtk.Button) else None
        found.append(words or ("given" if given else None))
        # A "Remove" alone does not say what it removes.
        if words == "Remove" and not given:
            found[-1] = None
    child = widget.get_first_child()
    while child:
        found += names(child)
        child = child.get_next_sibling()
    return found


def main(apps: str, settings_file: str, app: str) -> None:
    Gtk.init()
    host = SimpleNamespace(library=Library(Path(apps)), settings_file=Path(settings_file))
    window = AppSettings(host, app, "org.kitedroid.App")
    print(json.dumps(names(window.page)), flush=True)
    GLib.idle_add(sys.exit, 0)


if __name__ == "__main__":
    main(*sys.argv[1:])
