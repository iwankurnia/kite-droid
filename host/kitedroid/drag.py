"""Drag and drop between the desktop and one app's window. What is dragged in is read at the drop alone; what
is dragged out follows the clipboard's rules (clipboard.py)."""

from collections.abc import Callable

from gi.repository import Gdk, GLib, Gtk

from . import clipboard
from .messages import ClipRequest


class Drag:
    def __init__(
        self,
        window,
        board: clipboard.Clipboard,
        send: Callable[..., None],
    ) -> None:
        """`window` is the app's (window.py); `send(event, handle)` tells the app."""
        self.window, self.board, self.send = window, board, send
        # A drag of the app's own that is going on.
        self.own: Gdk.Drag | None = None
        self.outside = False
        self.taken: Gdk.Drop | None = None
        target = Gtk.DropTargetAsync(actions=Gdk.DragAction.COPY)
        target.connect("drag-enter", self._over, "enter")
        target.connect("drag-motion", self._over, "move")
        target.connect("drag-leave", self._left)
        target.connect("drop", self._dropped)
        window.layers.add_controller(target)
        self.target = target

    def close(self) -> None:
        """The window goes on without this app's part."""
        self.window.layers.remove_controller(self.target)

    def _mine(self, drop: Gdk.Drop) -> bool:
        return self.own is not None and drop.get_drag() is self.own

    def _said(self, drop: Gdk.Drop, step: str, x: float, y: float) -> dict:
        across, down = self.window.layers.app_point(x, y)
        formats = drop.get_formats().get_mime_types()
        return {
            "ev": "drag",
            "step": step,
            "x": across,
            "y": down,
            "mine": self._mine(drop),
            "mimes": clipboard.Clipboard.kinds(formats),
        }

    def _over(self, _: object, drop: Gdk.Drop, x: float, y: float, step: str) -> Gdk.DragAction:
        # Another app's drag that stays inside it is nothing to this one.
        formats = drop.get_formats().get_mime_types()
        if clipboard.INSIDE in formats and not self._mine(drop):
            return Gdk.DragAction(0)
        self.send(self._said(drop, step, x, y))
        return Gdk.DragAction.COPY

    def _left(self, _: object, drop: Gdk.Drop) -> None:
        # GTK also says that a drag has left once it was dropped here.
        if drop is not self.taken:
            self.send({"ev": "drag", "step": "leave"})

    def _dropped(self, _: object, drop: Gdk.Drop, x: float, y: float) -> bool:
        self.taken = drop
        said = self._said(drop, "drop", x, y)
        if said["mine"]:
            # The app has what it dragged.
            self.send(said)
            drop.finish(Gdk.DragAction.COPY)
            return True

        def given(words: dict, files: list[dict]) -> None:
            handle = clipboard.words_file(words) if words else None
            self.send(said | {"files": files, **({"file": True} if words else {})}, handle)

        def read(found: dict[str, bytes]) -> None:
            drop.finish(Gdk.DragAction.COPY)
            self.board.give(found, given)

        clipboard.Reading(drop, drop.get_formats().get_mime_types(), read)
        return True

    def start(self, request: ClipRequest, answer: Callable[[str], None]) -> None:
        """The app drags something. `answer("")` once it is under way."""
        if not self.board.may_write() or not self.window.held_down():
            request.close()
            answer("the person is not holding anything of the app's")
            return

        def begin(words: dict, files: list[tuple[str, str]], picture: bytes = b"") -> None:
            device = self.window.held_down()
            surface = self.window.window.get_surface()
            if not device or not surface:
                answer("the button is up again")
                return
            if request.outside:
                content = clipboard.offered(words, files, request.sensitive, picture)
            else:
                content = Gdk.ContentProvider.new_for_bytes(clipboard.INSIDE, GLib.Bytes.new(b"1"))
            drag = Gdk.Drag.begin(surface, device, content, Gdk.DragAction.COPY, 0, 0)
            if not drag:
                answer("the desktop did not take the drag")
                return
            # A program can leave a drag without an end; the next one takes its place.
            self.own, self.outside = drag, request.outside
            drag.connect("dnd-finished", lambda *_: self._ended(drag, True))
            drag.connect("cancel", lambda *_: self._ended(drag, False))
            icon = Gtk.Image.new_from_icon_name("text-x-generic")
            icon.set_pixel_size(48)
            Gtk.DragIcon.get_for_drag(drag).set_child(icon)
            # The desktop has the pointer now: the app's finger is taken away.
            self.window.let_go()
            answer("")

        # With no words and no files there is still a drag, of the app's own things.
        if not request.files:
            begin({}, [])
        else:
            self.board.collect(request, begin, answer)

    def _ended(self, drag: Gdk.Drag, dropped: bool) -> None:
        if self.own is drag:
            self.own = None
            drag.drop_done(dropped)
            # What was not to leave the app has reached nobody outside it.
            self.send({"ev": "drag", "step": "ended", "dropped": dropped and self.outside})
