"""Shows another process's pictures in a GTK 4 window, and gives each buffer back when GTK is done with it.

    viewer.py SOCKET --show picture|aligned|offload|offload-aligned
              [--back destroy|weak] [--title-bar] [--behind]

`aligned` places the picture on whole pixels of the screen, wherever GTK's scale puts the widget.
A line on standard input gives, as JSON, what happened since the line before. The end of the input ends it.
"""

import argparse
import array
import contextlib
import fcntl
import json
import math
import os
import socket
import struct
import sys
import threading
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, GLib, GObject, Graphene, Gtk

XBGR8888 = int.from_bytes(b"XB24", "little")
BUFFER = struct.Struct("=6I4I4IQ2I")
FRAME = struct.Struct("=4Iq")
F_GET_SEALS = 1034  # linux/fcntl.h
F_SEAL_SHRINK = 2


def next_pixel(place: float) -> int:
    """Upwards: rounded down, the picture's first row would lie half below the title bar."""
    return math.ceil(place - 0.01)


class Aligned(Gtk.Widget):
    """Draws a texture pixel for pixel: its corner goes to the next whole pixel of the screen."""

    texture: Gdk.Texture | None = None

    def set_paintable(self, texture: Gdk.Texture) -> None:
        self.texture = texture
        self.queue_draw()

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        if not self.texture:
            return
        native = self.get_native()
        scale = native.get_surface().get_scale()
        _, corner = self.compute_point(native, Graphene.Point().init(0, 0))
        away_x, away_y = native.get_surface_transform()
        moved = [
            next_pixel((at + away) * scale) / scale - (at + away)
            for at, away in ((corner.x, away_x), (corner.y, away_y))
        ]
        size = (self.texture.get_width() / scale, self.texture.get_height() / scale)
        snapshot.append_texture(self.texture, Graphene.Rect().init(*moved, *size))


class Viewer:
    def __init__(self, options: argparse.Namespace):
        self.options = options
        self.link = socket.socket(fileno=options.socket)
        # Python's recv_fds ignores its flags (MSG_DONTWAIT), so the socket itself has to be told.
        self.link.setblocking(False)
        self.buffers: dict[int, tuple] = {}
        self.current: tuple[int, int] | None = None
        self.painted = -1
        self.waiting: list[Gdk.FrameTimings] = []
        self.wrong_thread = 0
        self.reset()
        self.window = Gtk.Window(title="Pictures", decorated=options.title_bar)
        if options.title_bar:
            # A bar of GTK's own: sway would draw none.
            self.window.set_titlebar(Gtk.HeaderBar())
        picture = Aligned() if "aligned" in options.show else Gtk.Picture(content_fit=Gtk.ContentFit.FILL)
        self.picture = picture
        child = picture
        if "offload" in options.show:
            child = Gtk.GraphicsOffload(child=picture, black_background=options.behind)
        self.window.set_child(child)
        self.window.connect("realize", self.realised)
        self.window.present()

    def reset(self) -> None:
        self.received = self.shown = self.replaced = self.returned = 0
        self.since = time.monotonic()
        self.delays: list[float] = []
        self.presented: list[int] = []

    def realised(self, window: Gtk.Window) -> None:
        window.get_frame_clock().connect("after-paint", self.after_paint)
        formats = window.get_display().get_dmabuf_formats()
        every = [formats.get_format(i) for i in range(formats.get_n_formats())]
        known = sorted({modifier for fourcc, modifier in every if fourcc == XBGR8888})
        # Once the window has its place: how many real pixels the picture covers, and the layouts GTK takes.
        GLib.timeout_add(500, self.greet, known[:62], [None])
        GLib.io_add_watch(self.link.fileno(), GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP, self.hear)

    def greet(self, known: list[int], before: list) -> bool:
        """Says so once the size has stayed the same for half a second: sway moves a new window first."""
        size = self.pixels()
        if size == before[0] and size[1] > 0:
            self.link.send(array.array("Q", [*size, *known]))
            return False
        before[0] = size
        return True

    def pixels(self) -> tuple[int, int]:
        scale = self.window.get_surface().get_scale()
        _, corner = self.picture.compute_point(self.window, Graphene.Point().init(0, 0))
        away_x, away_y = self.window.get_surface_transform()
        left, top = corner.x + away_x, corner.y + away_y
        right, bottom = left + self.picture.get_width(), top + self.picture.get_height()
        across = next_pixel(right * scale) - next_pixel(left * scale)
        return across, next_pixel(bottom * scale) - next_pixel(top * scale)

    def hear(self, _: int, why: GLib.IOCondition) -> bool:
        with contextlib.suppress(BlockingIOError):
            while True:
                data, handles, _, _ = socket.recv_fds(self.link, 256, 4)
                if not data:
                    return False
                if data[0] == 1:
                    self.new_buffer(BUFFER.unpack(data), handles)
                else:
                    self.new_picture(*FRAME.unpack(data))
        return not why & GLib.IO_HUP

    def new_buffer(self, about: tuple, handles: list[int]) -> None:
        _, index, width, height, fourcc, planes = about[:6]
        stride, offset, (modifier, in_memory, _) = about[6:10], about[10:14], about[14:]
        if in_memory:
            # Mapped, not copied. Only what cannot be shortened may be mapped: else an app could end us.
            if not fcntl.fcntl(handles[0], F_GET_SEALS) & F_SEAL_SHRINK:
                raise ValueError("shared memory without a seal")
            if os.fstat(handles[0]).st_size < stride[0] * height:
                raise ValueError("shared memory smaller than its picture")
            pixels = GLib.MappedFile.new_from_fd(handles[0], False).get_bytes()
            how = getattr(Gdk.MemoryFormat, self.options.format)
            self.buffers[index] = (None, (width, height, how, pixels, stride[0]))
            return
        builder = Gdk.DmabufTextureBuilder(
            display=self.window.get_display(), width=width, height=height, fourcc=fourcc
        )
        builder.set_modifier(modifier)  # as a property, PyGObject calls most of its values out of range
        builder.set_n_planes(planes)
        for plane in range(planes):
            builder.set_fd(plane, handles[plane])
            builder.set_stride(plane, stride[plane])
            builder.set_offset(plane, offset[plane])
        self.buffers[index] = (builder, None)

    def new_picture(self, _: int, index: int, number: int, __: int, sent_ns: int) -> None:
        self.received += 1
        if self.current and self.current[0] != self.painted:
            self.replaced += 1
        builder, plain = self.buffers[index]
        if plain:
            texture = Gdk.MemoryTexture.new(*plain)
        elif self.options.back == "destroy":
            # The data is a bare pointer, not a Python object, and with 0 or None GTK refuses to build.
            texture = builder.build(lambda *_: self.give_back(index), 1)
        else:
            texture = builder.build(None, None)
        if plain or self.options.back == "weak":
            texture.weak_ref(self.give_back, index)
        self.picture.set_paintable(texture)
        self.current = (number, sent_ns)

    def give_back(self, index: int, *_: object) -> None:
        self.returned += 1
        self.wrong_thread += threading.current_thread() is not threading.main_thread()
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            self.link.send(struct.pack("=I", index))

    def after_paint(self, clock: Gdk.FrameClock) -> None:
        if self.current and self.current[0] != self.painted:
            self.painted = self.current[0]
            self.shown += 1
            self.delays.append((time.monotonic_ns() - self.current[1]) / 1e6)
            self.waiting.append(clock.get_current_timings())
        done = [timings for timings in self.waiting if timings.get_complete()]
        self.presented += [at for timings in done if (at := timings.get_presentation_time())]
        self.waiting = [timings for timings in self.waiting if not timings.get_complete()][-20:]

    def report(self) -> dict:
        gaps = [(b - a) / 1000 for a, b in zip(self.presented, self.presented[1:], strict=False)]
        delays = sorted(self.delays) or [0]
        surface = self.window.get_surface()
        seconds = time.monotonic() - self.since
        result = {
            "renderer": type(self.window.get_native().get_renderer()).__name__,
            "scale": surface.get_scale(),
            "size": self.pixels(),
            "per_second": round(self.shown / seconds, 2),
            "received": self.received,
            "shown": self.shown,
            "replaced": self.replaced,
            "returned": self.returned,
            "wrong_thread": self.wrong_thread,
            "delay_ms": [round(delays[len(delays) // 2], 1), round(delays[-1], 1)],
            "presented": len(self.presented),
            # Two turns of the screen or more between two pictures: somebody could see it.
            "long_gaps": sum(gap > 25 for gap in gaps),
            "longest_gap_ms": round(max(gaps, default=0), 1),
        }
        self.reset()
        return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("socket", type=int)
    parser.add_argument(
        "--show", choices=("picture", "offload", "aligned", "offload-aligned"), default="picture"
    )
    parser.add_argument("--back", choices=("destroy", "weak"), default="destroy")
    parser.add_argument("--format", default="R8G8B8X8", help="memory: how GTK is to read it")
    parser.add_argument("--title-bar", action="store_true")
    parser.add_argument("--behind", action="store_true", help="offload: may go below the window")
    options = parser.parse_args()
    Gtk.init()
    GObject.type_ensure(Aligned)
    viewer = Viewer(options)
    loop = GLib.MainLoop()

    def asked(*_: object) -> bool:
        if not sys.stdin.readline():
            loop.quit()
            return False
        print(json.dumps(viewer.report()), flush=True)
        return True

    GLib.io_add_watch(0, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP, asked)
    loop.run()


main()
