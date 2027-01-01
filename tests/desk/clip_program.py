"""A made-up program of the desktop's for the clipboard and for drag and drop. It uses the clipboard of the
desktop it runs on, which in the tests is the hidden one.

offer KIND [PATH]   puts something on the clipboard once its window has the keyboard, and drags the same
take                says what is on the clipboard, and ends
drop                says what is dropped on its window

Each line it prints is one JSON value."""

import json
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, GObject, Gtk


def say(**words) -> None:
    print(json.dumps(words), flush=True)


def content(kind: str, path: str) -> Gdk.ContentProvider:
    def raw(mime: str, data: bytes) -> Gdk.ContentProvider:
        return Gdk.ContentProvider.new_for_bytes(mime, GLib.Bytes.new(data))

    if kind == "text":
        return Gdk.ContentProvider.new_for_value("from the desktop")
    if kind == "html":
        parts = [Gdk.ContentProvider.new_for_value("rich words"), raw("text/html", b"<i>rich words</i>")]
        return Gdk.ContentProvider.new_union(parts)
    if kind == "png":
        pixels = Gdk.MemoryTexture.new(8, 8, Gdk.MemoryFormat.R8G8B8A8, GLib.Bytes.new(b"\xff" * 256), 32)
        return raw("image/png", pixels.save_to_png_bytes().get_data())
    files = Gdk.FileList.new_from_list([Gio.File.new_for_path(path)])
    return Gdk.ContentProvider.new_for_value(GObject.Value(Gdk.FileList, files))


def taken(clipboard: Gdk.Clipboard, then) -> None:
    formats = clipboard.get_formats().get_mime_types()
    found = {"mimes": formats}
    wanted = [one for one in ("text/plain;charset=utf-8", "text/html", "text/uri-list", "image/png")]
    wanted = [one for one in wanted if one in formats]

    def next_one() -> None:
        if not wanted:
            then(found)
            return
        mime = wanted.pop(0)

        def opened(source, result) -> None:
            stream, _ = source.read_finish(result)
            sink = Gio.MemoryOutputStream.new_resizable()
            flags = Gio.OutputStreamSpliceFlags.CLOSE_TARGET

            def spliced(out, done) -> None:
                out.splice_finish(done)
                data = out.steal_as_bytes().get_data()
                if mime == "image/png":
                    found[mime] = len(data)
                else:
                    found[mime] = data.decode(errors="replace")
                if mime == "text/uri-list":
                    paths = [Gio.File.new_for_uri(uri).get_path() for uri in found[mime].split()]
                    found["files"] = [Path(one).read_bytes().decode(errors="replace") for one in paths]
                next_one()

            sink.splice_async(stream, flags, GLib.PRIORITY_DEFAULT, None, spliced)

        clipboard.read_async([mime], GLib.PRIORITY_DEFAULT, None, opened)

    next_one()


def main() -> None:
    mode, *rest = sys.argv[1:]
    loop = GLib.MainLoop()
    label = Gtk.Label(label="SOURCE" if mode == "offer" else "TARGET")
    window = Gtk.Window(title=f"made up {mode}", child=label)
    done = []

    def put(*_) -> None:
        # The desktop takes a clipboard only from a program that was just clicked.
        window.get_display().get_clipboard().set_content(content(*kind))
        say(offered=kind[0])

    def active(*_) -> None:
        if window.is_active() and not done:
            done.append(True)
            # The clipboard's offer comes with the keyboard, a moment after the window says it is active.
            GLib.timeout_add(300, lambda: taken(window.get_display().get_clipboard(), told))

    def told(found: dict) -> None:
        say(**found)
        loop.quit()

    if mode == "offer":
        kind = (rest[0], rest[1] if len(rest) > 1 else "")
        click = Gtk.GestureClick()
        click.connect("released", put)
        label.add_controller(click)
        source = Gtk.DragSource(actions=Gdk.DragAction.COPY)
        source.connect("prepare", lambda *_: content(*kind))
        label.add_controller(source)
        say(ready=True)
    if mode == "take":
        window.connect("notify::is-active", active)
    if mode == "drop":
        # As a real program does, it takes only the types it knows.
        known = Gdk.ContentFormats.new(["text/uri-list", "text/plain;charset=utf-8", "image/png"])
        target = Gtk.DropTargetAsync(formats=known, actions=Gdk.DragAction.COPY)

        def dropped(_, drop, x, y) -> bool:
            def after(found: dict) -> None:
                say(**found)
                drop.finish(Gdk.DragAction.COPY)

            taken(drop, after)
            return True

        target.connect("drop", dropped)
        label.add_controller(target)
        say(ready=True)
    window.present()
    loop.run()


if __name__ == "__main__":
    main()
