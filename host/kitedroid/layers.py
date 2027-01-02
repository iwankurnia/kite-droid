"""An app's layers on the screen, one over the other, and their buffers on the way back.

The app draws into a buffer again only after `released`. So a buffer is turned into a texture when it is
first shown, and given back when nothing reads that texture any more: when GTK has dropped it, or a while
after it left the screen (T100).
"""

import math
import traceback
from collections.abc import Callable

from gi.repository import Gdk, GLib, Graphene, Gtk

from . import messages
from .messages import BadMessage, Buffer, Present, Shm, Unbuffer

# For the four formats of messages.FOURCC: the bytes' order in memory, as GTK names it.
MEMORY = {
    messages.FOURCC["AR24"]: Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED,
    messages.FOURCC["XR24"]: Gdk.MemoryFormat.B8G8R8X8,
    messages.FOURCC["AB24"]: Gdk.MemoryFormat.R8G8B8A8_PREMULTIPLIED,
    messages.FOURCC["XB24"]: Gdk.MemoryFormat.R8G8B8X8,
}
# Of one app at once, with those that it gave up while something here still reads them.
BUFFERS_AT_MOST = 256
# Plain memory counts as ours once it is read, holes in it too. Three pictures each for ten layers in 4K.
SHARED_AT_MOST = 1 << 30


def next_pixel(place: float) -> int:
    """Upwards: rounded down, the picture's first row would lie half below the title bar (T77)."""
    return math.ceil(place - 0.01)


class Held:
    """One buffer as the app announced it."""

    def __init__(self, message: Buffer | Shm):
        self.about = message
        self.textures = 0
        self.waits = 0  # pictures waiting for their fence that will show it
        self.lent = False  # the app has sent it and not got it back
        self.read = False  # GTK or the desktop may still look into it
        self.shows = 0  # how many times it came to the screen
        self.forgotten = False
        self.size = message.stride * message.h if isinstance(message, Shm) else 0
        self.pixels = None
        if isinstance(message, Shm):
            # Mapped, not copied; the mapping stays when the file is closed.
            try:
                self.pixels = GLib.MappedFile.new_from_fd(message.files[0], False).get_bytes()
            except GLib.Error as error:
                raise BadMessage(f"shared memory that cannot be mapped: {error.message}") from error
            message.close()

    def texture(self, display: Gdk.Display, dropped: Callable[[], None]) -> Gdk.Texture:
        about = self.about
        if isinstance(about, Shm):
            texture = Gdk.MemoryTexture.new(about.w, about.h, MEMORY[about.fourcc], self.pixels, about.stride)
            texture.weak_ref(dropped)
            return texture
        builder = Gdk.DmabufTextureBuilder(
            display=display, width=about.w, height=about.h, fourcc=about.fourcc
        )
        builder.set_modifier(about.modifier)  # T76: not as a property
        builder.set_n_planes(len(about.planes))
        for number, plane in enumerate(about.planes):
            builder.set_fd(number, about.files[number])
            builder.set_stride(number, plane.stride)
            builder.set_offset(number, plane.offset)
        # T76: the data is a bare pointer and must not be 0.
        return builder.build(lambda *_: dropped(), 1)

    def close_if_unused(self) -> bool:
        """Once the app has given it up and nothing here needs it. Whether that is so."""
        if self.forgotten and not self.textures and not self.waits:
            self.about.close()
            return True
        return False


class Layers(Gtk.Widget):
    """Draws the layers pixel for pixel, their corner at the next whole pixel of the screen."""

    __gtype_name__ = "KiteDroidLayers"

    def __init__(self, released: Callable[[int, int, int], None], failed: Callable[[str], None]):
        """`failed` is told when something goes wrong outside the handling of a message."""
        super().__init__(hexpand=True, vexpand=True, focusable=True, overflow=Gtk.Overflow.HIDDEN)
        self.released = released
        self.failed = failed
        self.held: dict[tuple[int, int], Held] = {}
        self.kept: set[Held] = set()  # these and what was given up, but is not closed yet
        self.shown: list[tuple[messages.Placed, Gdk.Texture]] = []
        # By buffer and not by number: the app may give a number up and use it again while one waits.
        self.textures: dict[Held, Gdk.Texture] = {}
        self.seq = 0  # of the last present that came, shown or not
        self.waiting: tuple[Present, list[Held], set[int]] | None = None
        self.left: list[tuple[Held, int]] = []  # shown until now, but not by the next frame

    # --- what the app says ---

    def announce(self, message: Buffer | Shm) -> None:
        key = (message.layer, message.buf)
        if key in self.held:
            raise BadMessage("a buffer is announced twice")
        if len(self.kept) >= BUFFERS_AT_MOST:
            raise BadMessage("too many buffers")
        size = message.stride * message.h if isinstance(message, Shm) else 0
        if size + sum(held.size for held in self.kept) > SHARED_AT_MOST:
            raise BadMessage("too much shared memory")
        self.held[key] = held = Held(message)
        self.kept.add(held)

    def _close_if_unused(self, held: Held) -> None:
        if held.close_if_unused():
            self.kept.discard(held)

    def forget(self, message: Unbuffer) -> None:
        held = self.held.pop((message.layer, message.buf), None)
        if held:
            held.forgotten = True
            self._close_if_unused(held)

    def present(self, message: Present) -> None:
        keys = [(one.layer, one.buf) for one in message.layers]
        if any(key not in self.held for key in keys):
            raise BadMessage("a buffer that was not announced is shown")
        buffers = [self.held[key] for key in keys]
        self.seq = message.seq
        for held in buffers:
            held.lent = True
        overtaken = self._drop_waiting()
        if message.files:
            self._wait(message, buffers)
        else:
            self._show(message, buffers)
        for held in overtaken:
            self._settle(held)

    def _wait(self, message: Present, buffers: list[Held]) -> None:
        # GTK takes no fence: the picture waits here until the chip has finished drawing it.
        sources: set[int] = set()
        self.waiting = (message, buffers, sources)
        for held in buffers:
            held.waits += 1
        for handle in message.files:
            sources.add(
                GLib.unix_fd_add_full(
                    GLib.PRIORITY_DEFAULT, handle, GLib.IOCondition.IN, self._fence_passed, sources
                )
            )

    def clear(self) -> None:
        """The app has gone."""
        everything = set(self.held.values())
        if self.waiting:
            message, buffers, sources = self.waiting
            for source in sources:
                GLib.source_remove(source)
            message.close()
            everything.update(buffers)
            self.waiting = None
        self.released = lambda *_: None
        self.shown = []
        self.left = []
        self.textures = {}
        self.held = {}
        for held in everything:
            held.forgotten = True
            held.waits = 0
            self._close_if_unused(held)
        self.queue_draw()

    def _fence_passed(self, _: int, __: GLib.IOCondition, sources: set[int]) -> bool:
        sources.discard(GLib.main_current_source().get_id())
        if sources:
            return False
        message, buffers, _sources = self.waiting
        self.waiting = None
        message.close()
        for held in buffers:
            held.waits -= 1
        # Nobody above catches: whatever goes wrong here ends this app and no other.
        try:
            self._show(message, buffers)
        except BadMessage as error:
            self.failed(str(error))
        except Exception as error:  # noqa: BLE001
            traceback.print_exc()
            self.failed(f"fault: {error!r}")
        finally:
            for held in buffers:
                self._close_if_unused(held)
        return False

    def _drop_waiting(self) -> list[Held]:
        """A picture that a newer one overtook is never shown. These were its buffers."""
        if not self.waiting:
            return []
        older, buffers, sources = self.waiting
        for source in sources:
            GLib.source_remove(source)
        older.close()
        self.waiting = None
        for held in buffers:
            held.waits -= 1
        return buffers

    def _show(self, message: Present, buffers: list[Held]) -> None:
        before = self.textures
        self.textures = {held: before.get(held) or self._texture(held) for held in buffers}
        self.left += [(held, held.shows) for held in before if held not in self.textures]
        self.shown = [(one, self.textures[held]) for one, held in zip(message.layers, buffers, strict=True)]
        self.queue_draw()

    def _texture(self, held: Held) -> Gdk.Texture:
        held.textures += 1
        held.shows += 1
        held.read = True

        def dropped(*_: object) -> None:
            held.textures -= 1
            if not held.textures:
                held.read = False
                self._settle(held)

        try:
            return held.texture(self.get_display(), dropped)
        except GLib.Error as error:
            held.textures -= 1
            raise BadMessage(f"GTK does not take the buffer: {error.message}") from error

    def _watch_what_left(self) -> None:
        """T100: GTK clears one of its up to four frames only when it draws into it again, so a texture may be
        kept long after its last use. But the frame clock stands still until the desktop has taken the frame
        just drawn, and one tick later the frame before that is off the screen: then nobody looks any more.
        """
        gone, self.left = self.left, []
        ticks = iter((True, False))

        def tick(*_: object) -> bool:
            if next(ticks):
                return True
            for held, shows in gone:
                if held.shows == shows and held not in self.textures:
                    held.read = False
                    self._settle(held)
            return False

        self.add_tick_callback(tick)

    def _settle(self, held: Held) -> None:
        """Gives a buffer back if nothing needs it. Also after `unbuffer`: until now the app must not draw
        into it. If it was announced once more since, that one is given back when it is not needed either.

        The app hears that this is so as of the last present that came, shown or not: it does not listen to a
        word about an earlier one.
        """
        if held.lent and not held.read and not held.waits:
            held.lent = False
            now = self.held.get((held.about.layer, held.about.buf), held)
            if now is held or not now.lent:
                self.released(held.about.layer, held.about.buf, self.seq)
        self._close_if_unused(held)

    # --- where it is, in real pixels ---

    def place(self) -> tuple[float, float, float] | None:
        """The screen's scale, and the widget's corner on the surface in its units. None before there is
        a surface."""
        native = self.get_native()
        if not native or not native.get_surface():
            return None
        found, corner = self.compute_point(native, Graphene.Point().init(0, 0))
        if not found:
            return None
        away_x, away_y = native.get_surface_transform()
        return native.get_surface().get_scale(), corner.x + away_x, corner.y + away_y

    def pixels(self) -> tuple[int, int, float] | None:
        """How many whole pixels of the screen the widget covers, and the scale."""
        place = self.place()
        if not place:
            return None
        scale, left, top = place
        across = next_pixel((left + self.get_width()) * scale) - next_pixel(left * scale)
        down = next_pixel((top + self.get_height()) * scale) - next_pixel(top * scale)
        return across, down, scale

    def app_point(self, x: float, y: float) -> tuple[float, float]:
        """A point of the surface, in the app's pixels."""
        scale, left, top = self.place()
        return x * scale - next_pixel(left * scale), y * scale - next_pixel(top * scale)

    def widget_point(self, x: float, y: float) -> tuple[float, float]:
        """A point of the app's, in the widget's units: `app_point` the other way."""
        place = self.place()
        if not place:
            return 0.0, 0.0
        scale, left, top = place
        return (x + next_pixel(left * scale)) / scale - left, (y + next_pixel(top * scale)) / scale - top

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        place = self.place()
        if not place:
            return
        if self.left:
            self._watch_what_left()
        scale, left, top = place
        # From the widget's units to the first whole pixel.
        start = [next_pixel(at * scale) / scale - at for at in (left, top)]
        for one, texture in self.shown:
            if one.dim:
                shade = Gdk.RGBA()
                shade.alpha = one.dim / 255
                whole = Graphene.Rect().init(0, 0, self.get_width() + 1, self.get_height() + 1)
                snapshot.append_color(shade, whole)
            area = self._area(start, scale, (one.x, one.y, one.w, one.h))
            if one.crop:
                snapshot.push_clip(self._area(start, scale, one.crop))
            snapshot.append_texture(texture, area)
            if one.crop:
                snapshot.pop()

    @staticmethod
    def _area(start: list[float], scale: float, pixels: tuple[int, int, int, int]) -> Graphene.Rect:
        """In the widget's units."""
        x, y, w, h = pixels
        return Graphene.Rect().init(start[0] + x / scale, start[1] + y / scale, w / scale, h / scale)
