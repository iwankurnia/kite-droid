"""Runs what takes a while and shows a small window for it, once it has taken two seconds: the steps, and a
button to cancel. The work runs in a thread of its own; this one waits for events and nothing else.
"""

import contextlib
import signal
import sys
import threading
from collections.abc import Callable
from typing import TypeVar

from .toolbox import Cancel

AFTER_SECONDS = 2
Done = TypeVar("Done")
Progress = Callable[[int, int, str], None]


def _gtk():
    """GTK where there is a desktop to draw on, else None."""
    try:
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("GdkWayland", "4.0")
        from gi.repository import Gtk

        return Gtk if Gtk.init_check() else None
    except (ImportError, ValueError):
        return None


class _Window:
    def __init__(self, gtk, app_id: str, title: str, cancel: Cancel) -> None:
        from gi.repository import GdkWayland

        self.window = gtk.Window(title=title, default_width=360, resizable=False)
        box = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=12)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{side}")(18)
        top = gtk.Label(label=title, wrap=True, xalign=0)
        top.add_css_class("title-3")
        box.append(top)
        self.said = gtk.Label(wrap=True, xalign=0, max_width_chars=40)
        box.append(self.said)
        self.bar = gtk.ProgressBar()
        box.append(self.bar)
        self.button = gtk.Button(label="Cancel", halign=gtk.Align.END)
        box.append(self.button)

        def stop(*_: object) -> bool:
            self.button.set_sensitive(False)
            self.said.set_label("Cancelling…")
            cancel()
            return True

        def named(window) -> None:
            surface = window.get_surface()
            if isinstance(surface, GdkWayland.WaylandToplevel):
                surface.set_application_id(app_id)

        self.button.connect("clicked", stop)
        self.window.connect("close-request", stop)
        self.window.connect("map", named)
        self.window.set_child(box)

    def show(self, step: int, total: int, what: str) -> None:
        if self.button.get_sensitive():
            self.said.set_label(f"{what} (step {step + 1} of {total})")
            # What is done, not what is begun.
            self.bar.set_fraction(step / total)


def run(job: Callable[[Progress, Cancel], Done], title: str, app_id: str) -> Done:
    """What `job(progress, cancel)` gives, or raises."""
    from gi.repository import GLib

    gtk = _gtk()
    cancel = Cancel()
    loop = GLib.MainLoop()
    ended: list[tuple[bool, object]] = []
    window: _Window | None = None
    latest: tuple[int, int, str] | None = None

    def told(step: int, total: int, what: str) -> None:
        nonlocal latest
        latest = (step, total, what)
        if window:
            window.show(*latest)

    def progress(step: int, total: int, what: str) -> None:
        print(f"kite-droid: {what} ({step + 1} of {total})", file=sys.stderr, flush=True)
        GLib.idle_add(told, step, total, what)

    def appear() -> bool:
        nonlocal window, timer
        timer = 0
        if not ended and gtk:
            window = _Window(gtk, app_id, title, cancel)
            if latest:
                window.show(*latest)
            window.window.present()
        return False

    def work() -> None:
        try:
            ended.append((True, job(progress, cancel)))
        except BaseException as error:  # noqa: BLE001 - handed to the caller
            ended.append((False, error))
        finally:
            GLib.idle_add(loop.quit)

    timer = GLib.timeout_add_seconds(AFTER_SECONDS, appear)
    interrupted = GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, lambda: cancel() or True)
    thread = threading.Thread(target=work)
    thread.start()
    try:
        loop.run()
    finally:
        cancel_on_the_way_out = not ended
        if cancel_on_the_way_out:
            cancel()
        thread.join()
        with contextlib.suppress(Exception):
            GLib.source_remove(interrupted)
        if timer:
            GLib.source_remove(timer)
        if window:
            window.window.destroy()
    good, value = ended[0]
    if not good:
        raise value
    return value


def tell(headline: str, said: str, app_id: str) -> None:
    """A sentence in a window of its own, for who started this from a menu; waits until it is closed."""
    from gi.repository import GLib

    if not _gtk():
        return
    from . import life

    loop = GLib.MainLoop()
    notice = life.Notice(app_id, headline, said, [("Close", loop.quit)], loop.quit)
    loop.run()
    notice.destroy()
