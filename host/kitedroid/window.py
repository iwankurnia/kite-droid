"""One app's window: an ordinary one with the desktop's own title bar. It tells the app its size in real
pixels, and what is done to it."""

from collections.abc import Callable

from gi.repository import Gdk, GdkWayland, GLib, Gtk

from . import keys
from .entry import Entry
from .layers import Layers
from .messages import (
    Background,
    BadMessage,
    Buffer,
    Cursor,
    Message,
    Present,
    Shm,
    TextInput,
    Title,
    Unbuffer,
)
from .theme import Theme

# A phone's shape, in the desktop's own units. The desktop may give another.
FIRST_SIZE = (360, 640)
MOUSE = "mouse"


class AppWindow:
    def __init__(
        self,
        app_id: str,
        title: str,
        send: Callable[[dict], None],
        shut: Callable[[], None],
        failed: Callable[[str], None],
        theme: Theme,
        token: str = "",
        unseen: bool = False,
    ):
        """`send` takes what the app is to hear; `shut` is called when the person closes the window. An
        `unseen` one is not shown until it is activated."""
        self.send = send
        self.shut = shut
        self.app_id = app_id
        self.name = title
        self.theme = theme
        self.colour_css: Gtk.CssProvider | None = None
        self.fingers = keys.Fingers()
        self.pointer = (0.0, 0.0)
        self.button = 1
        # The device that holds a button or a finger down in the window now, which a drag needs.
        self.holding: Gdk.Device | None = None
        self.pressed: set[int] = set()
        self.told: dict | None = None
        self.when_placed: list[Callable[[dict], None]] = []
        self.draw_wanted = False
        self.layers = Layers(self._released, failed)
        self.window = Gtk.Window(title=title, default_width=FIRST_SIZE[0], default_height=FIRST_SIZE[1])
        offload = Gtk.GraphicsOffload(child=self.layers)
        # Since GTK 4.16; Ubuntu 24.04 has 4.14.
        if offload.find_property("black-background"):
            offload.set_black_background(True)
        self.cover: Gtk.Box | None = None
        self.cover_css: Gtk.CssProvider | None = None
        self.stack = Gtk.Overlay(child=offload)
        self.window.set_child(self.stack)
        self.window.connect("realize", self._realised)
        # A window shown again after `hide` is a new one to the desktop, which GDK names after the program.
        self.window.connect_after("map", lambda _: self.told and self._name())
        self.window.connect("close-request", lambda _: self.shut() or True)
        self.window.connect("notify::is-active", lambda *_: self._changed())
        self._listen()
        theme.listeners.append(self._themed)
        self.unseen = unseen
        # The app was told a size before there was a window to have one.
        self.guessed = False
        if not unseen:
            self.activate(token)
        self.layers.grab_focus()

    def adopt(
        self, send: Callable[[dict], None], shut: Callable[[], None], failed: Callable[[str], None]
    ) -> None:
        """Another process of the same app takes the window over; the old picture goes."""
        self.send, self.shut, self.layers.failed = send, shut, failed
        self.layers.clear()
        self.draw_wanted = False
        self.pressed.clear()
        self.fingers = keys.Fingers()

    def hide(self) -> None:
        """Out of sight as if closed, with all it holds."""
        self.window.set_visible(False)

    def fills_the_screen(self) -> bool:
        # One that was closed while it filled the screen is still said to do so.
        return self.window.get_visible() and self.window.is_fullscreen()

    def visible_now(self) -> bool:
        return bool(self.told and self.told["visible"])

    def held_down(self) -> Gdk.Device | None:
        return self.holding if self.fingers.down else None

    def let_go(self) -> None:
        """Takes the app's touch away, as Android does when a drag begins."""
        if said := self.fingers.cancel():
            self.send(said | {"time": 0, "source": "touch"})

    def activate(self, token: str = "") -> None:
        """Brings the window forward. `token` is the desktop's word that the person asked for it."""
        if token:
            self.window.set_startup_id(token)
        self.unseen = False
        self.window.present()

    def splash(self, icon: str | None, colour: int) -> None:
        """What is seen until the app's first picture: its icon on its colour (0xAARRGGBB, 0 for none)."""
        self.cover = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.cover.add_css_class("background")
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, vexpand=True)
        inner.set_valign(Gtk.Align.CENTER)
        if icon:
            picture = Gtk.Image.new_from_file(icon)
            picture.set_pixel_size(96)
            inner.append(picture)
        self.cover.append(inner)
        if colour:
            name = f"kd-cover-{id(self)}"
            self.cover.add_css_class(name)
            self.cover_css = Gtk.CssProvider()
            self.cover_css.load_from_string(f"box.{name} {{ background: #{colour & 0xFFFFFF:06x}; }}")
            Gtk.StyleContext.add_provider_for_display(
                self.window.get_display(), self.cover_css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )
        self.stack.add_overlay(self.cover)

    def uncover(self) -> None:
        if self.cover:
            self.stack.remove_overlay(self.cover)
            self.cover = None
        if self.cover_css:
            Gtk.StyleContext.remove_provider_for_display(self.window.get_display(), self.cover_css)
            self.cover_css = None

    def take(self, message: Message) -> None:
        if isinstance(message, (Buffer, Shm)):
            self.layers.announce(message)
        elif isinstance(message, Unbuffer):
            self.layers.forget(message)
        elif isinstance(message, Present):
            self.layers.present(message)
            self.draw_wanted = True
            self.layers.queue_draw()
        elif isinstance(message, TextInput):
            self.entry.field(message)
        elif isinstance(message, Cursor):
            self.layers.set_cursor_from_name(message.name)
        elif isinstance(message, Title):
            self.window.set_title(message.text or self.name)
            self._colour(message.colour)
        elif isinstance(message, Background):
            self.window.minimize()
        else:
            raise BadMessage(f"{type(message).__name__} is not for a window")

    def export(self, then: Callable[[str, Callable[[], None]], None]) -> None:
        """Names the window for another program, so that its own window can belong to this one: `then` gets
        the name ("" where there is none) and what gives it up again."""
        surface = self.window.get_surface() if self.window.get_realized() else None
        if isinstance(surface, GdkWayland.WaylandToplevel):

            def exported(_surface: object, handle: str, *_: object) -> None:
                drop = getattr(surface, "drop_exported_handle", None)  # GTK 4.12
                then(f"wayland:{handle}", (lambda: drop(handle)) if drop else surface.unexport_handle)

            if surface.export_handle(exported):
                return
        number = getattr(surface, "get_xid", None)
        then(f"x11:{number():x}" if number else "", lambda: None)

    def about(self, answer: Callable[[dict], None]) -> None:
        """Calls `answer` with the window's size and state, once it has them."""
        if self.told:
            answer(self.told)
        elif self.unseen:
            self.guessed = True
            width, height = FIRST_SIZE
            answer(
                {
                    "w": width,
                    "h": height,
                    "density": 160,
                    "dark": self.theme.dark,
                    "font": self.theme.font,
                    "visible": False,
                    "focused": False,
                }
            )
        else:
            self.when_placed.append(answer)

    def destroy(self) -> None:
        """Safe to call twice."""
        self.send = lambda _: None
        if self._themed not in self.theme.listeners:
            return
        self.theme.listeners.remove(self._themed)
        self.uncover()
        self._colour(None)
        self.layers.clear()
        self.window.destroy()

    def _themed(self) -> None:
        self._changed()

    def _colour(self, colour: int | None) -> None:
        """The title bar in the app's accent, where GTK draws the bar."""
        display = self.window.get_display()
        if self.colour_css:
            Gtk.StyleContext.remove_provider_for_display(display, self.colour_css)
            self.colour_css = None
        self.window.remove_css_class(f"kd-{id(self)}")
        if colour is None:
            return
        red, green, blue = colour >> 16, colour >> 8 & 255, colour & 255
        ink = "#000000" if 299 * red + 587 * green + 114 * blue > 150000 else "#ffffff"
        self.window.add_css_class(f"kd-{id(self)}")
        self.colour_css = Gtk.CssProvider()
        self.colour_css.load_from_string(
            f"window.kd-{id(self)} headerbar {{ background: #{colour:06x}; color: {ink}; }}"
        )
        Gtk.StyleContext.add_provider_for_display(
            display, self.colour_css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    # --- size and state ---

    def _realised(self, window: Gtk.Window) -> None:
        surface = window.get_surface()
        # T78: what a new window says first is wrong; every later change is told too.
        surface.connect("layout", lambda *_: GLib.idle_add(self._changed))
        surface.connect("notify::scale", lambda *_: GLib.idle_add(self._changed))
        surface.connect("notify::state", lambda *_: GLib.idle_add(self._changed))
        window.get_frame_clock().connect("after-paint", self._painted)

    def _state(self) -> dict | None:
        place = self.layers.pixels()
        if not place or place[0] < 1 or place[1] < 1:
            return None
        across, down, scale = place
        state = self.window.get_surface().get_state()
        return {
            "w": across,
            "h": down,
            "density": round(160 * scale),
            "dark": self.theme.dark,
            "font": self.theme.font,
            "visible": not state & Gdk.ToplevelState.SUSPENDED,
            "focused": self.window.is_active(),
        }

    def _name(self) -> None:
        surface = self.window.get_surface()
        if isinstance(surface, GdkWayland.WaylandToplevel):
            surface.set_application_id(self.app_id)

    def _changed(self) -> bool:
        now = self._state() if self.window.get_realized() else None
        if now and now != self.told:
            first = self.told is None
            self.told = now
            if first:
                # The desktop file's name, so that docks and switchers show the right icon. Only now is there
                # a window at the desktop to tell it to: GDK makes it when the first layout is asked for, and
                # gives it the program's name.
                self._name()
                if self.guessed:
                    self.send({"ev": "configure", **now})
                for answer in self.when_placed:
                    answer(now)
                self.when_placed.clear()
            else:
                self.send({"ev": "configure", **now})
        return False

    def _painted(self, clock: Gdk.FrameClock) -> None:
        # Changes of place that no signal of the surface tells, such as a title bar that grew.
        self._changed()
        if not self.draw_wanted or self.layers.waiting:
            return
        self.draw_wanted = False
        interval, _ = clock.get_refresh_info(clock.get_frame_time())
        self.send({"ev": "frame", "time": clock.get_frame_time() * 1000, "interval": interval * 1000})

    def _released(self, layer: int, buf: int, seq: int) -> None:
        self.send({"ev": "released", "layer": layer, "buf": buf, "seq": seq})

    # --- input ---

    def _listen(self) -> None:
        pointer = Gtk.EventControllerLegacy()
        pointer.connect("event", self._pointed)
        self.layers.add_controller(pointer)
        scroll = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES)
        scroll.connect("scroll", self._scrolled)
        self.layers.add_controller(scroll)
        self.entry = Entry(self.layers, self.layers.widget_point, lambda said: self.send(said))
        keyboard = Gtk.EventControllerKey()
        keyboard.set_im_context(self.entry.context)
        keyboard.connect("key-pressed", self._key, True)
        keyboard.connect("key-released", self._key, False)
        self.layers.add_controller(keyboard)

    def _key(self, _: object, value: int, __: int, state: Gdk.ModifierType, down: bool) -> bool:
        meta = (
            (keys.SHIFT if state & Gdk.ModifierType.SHIFT_MASK else 0)
            | (keys.CTRL if state & Gdk.ModifierType.CONTROL_MASK else 0)
            | (keys.ALT if state & Gdk.ModifierType.ALT_MASK else 0)
            | (keys.META if state & Gdk.ModifierType.SUPER_MASK else 0)
        )
        name = Gdk.keyval_name(value) or ""
        if name == "Escape":
            if down:
                self.send({"ev": "back"})
            return True
        code = keys.code_of(name, meta)
        if code is None:
            return False
        if down:
            repeat = code in self.pressed
            self.pressed.add(code)
        elif code in self.pressed:
            repeat = False
            self.pressed.discard(code)
        else:
            return False
        self.send({"ev": "key", "down": down, "code": code, "meta": meta, "repeat": repeat})
        return True

    def _pointed(self, controller: Gtk.EventControllerLegacy, _: object) -> bool:
        # PyGObject gives the signal's own argument as None for a Gdk.Event.
        event = controller.get_current_event()
        kind = event.get_event_type()
        found, x, y = event.get_position()
        if kind in (Gdk.EventType.BUTTON_PRESS, Gdk.EventType.TOUCH_BEGIN):
            self.holding = event.get_device()
        if kind == Gdk.EventType.TOUCH_CANCEL or kind == Gdk.EventType.GRAB_BROKEN:
            self._touch(self.fingers.cancel(), "touch", event)
            return False
        if kind == Gdk.EventType.LEAVE_NOTIFY:
            # A press that leaves the window goes on until the button is up.
            if MOUSE not in self.fingers.down:
                self._touch(keys.hover(*self.pointer, keys.HOVER_EXIT), MOUSE, event)
            return False
        if not found:
            return False
        x, y = self.layers.app_point(x, y)
        touches = {Gdk.EventType.TOUCH_BEGIN, Gdk.EventType.TOUCH_UPDATE, Gdk.EventType.TOUCH_END}
        if kind in touches:
            finger = event.get_event_sequence()
            act = {
                Gdk.EventType.TOUCH_BEGIN: self.fingers.press,
                Gdk.EventType.TOUCH_UPDATE: self.fingers.move,
                Gdk.EventType.TOUCH_END: self.fingers.lift,
            }[kind]
            self._touch(act(finger, x, y), "touch", event)
        elif kind in (Gdk.EventType.BUTTON_PRESS, Gdk.EventType.BUTTON_RELEASE):
            if event.get_button() == 8:  # the mouse's back button
                if kind == Gdk.EventType.BUTTON_PRESS:
                    self.send({"ev": "back"})
                return True
            if event.get_button() not in (1, 3):
                return False
            if kind == Gdk.EventType.BUTTON_PRESS:
                self.layers.grab_focus()
                self.button = event.get_button()
                self._touch(self.fingers.press(MOUSE, x, y), MOUSE, event)
            else:
                self._touch(self.fingers.lift(MOUSE, x, y), MOUSE, event)
        elif kind == Gdk.EventType.MOTION_NOTIFY:
            self.pointer = (x, y)
            if MOUSE in self.fingers.down:
                self._touch(self.fingers.move(MOUSE, x, y), MOUSE, event)
            else:
                self._touch(keys.hover(x, y), MOUSE, event)
            return False
        else:
            return False
        self.pointer = (x, y)
        return True

    def _touch(self, said: dict | None, source: str, event: Gdk.Event) -> None:
        if said:
            said |= {"time": event.get_time(), "source": source}
            if source == MOUSE:
                said["button"] = self.button
            self.send(said)

    def _scrolled(self, controller: Gtk.EventControllerScroll, dx: float, dy: float) -> bool:
        smooth = controller.get_unit() == Gdk.ScrollUnit.SURFACE
        if smooth:
            scale = self.window.get_surface().get_scale()
            dx, dy = dx * scale, dy * scale
        x, y = self.pointer
        self.send({"ev": "scroll", "x": x, "y": y, "dx": dx, "dy": dy, "smooth": smooth})
        return True
