"""What the person is told when an app stops or hangs. The words of an app are never markup, never a title or
a button, and are cut short and cleared of control characters before they are shown."""

from collections.abc import Callable

from gi.repository import GdkWayland, GLib, Gtk

# Before the words of a crash in what a box printed (runtime/java/org/kitedroid/start/Crash.java, crash.c).
MARK = b"KD-CRASH "
LINES_AT_MOST = 200
LINE_AT_MOST = 300
NAME_AT_MOST = 40
QUOTES = '"\u201c\u201d\u201e\u201f\u00ab\u00bb\uff02\u2033'
# Letters and signs that draw nothing, though they count as printable.
UNSEEN = "\u115f\u1160\u2800\u3164\uffa0"


def clean(text: str, lines: int = LINES_AT_MOST) -> str:
    """Only what can be printed, in at most so many lines of a bounded length."""
    kept = text.split("\n")[:lines]
    return "\n".join(
        "".join(c for c in line.replace("\t", "    ")[:LINE_AT_MOST] if c.isprintable()) for line in kept
    )


def named(title: str, app_id: str) -> str:
    """An app's name inside a sentence of ours, which it must not be able to change: "Nobody is sharing your
    screen" is a name too. So it stands in quotation marks, has none of its own, and is short."""
    words = " ".join(clean(title, 1).split())
    words = "".join(c for c in words if c not in QUOTES + UNSEEN).strip()
    if not any(c.isalnum() for c in words):
        words = app_id
    if len(words) > NAME_AT_MOST:
        words = words[: NAME_AT_MOST - 1].rstrip() + "\u2026"
    return f"\u201c{words}\u201d"


def report(printed: bytes) -> str | None:
    """What the app's own side said of its crash, or None."""
    at = printed.rfind(MARK)
    if at < 0:
        return None
    return clean(printed[at + len(MARK) :].decode(errors="replace")).strip()


class Notice:
    """A small window of ours about an app: a sentence, buttons, and perhaps details to unfold. Closing it
    calls `closed`, as does nothing else."""

    def __init__(
        self,
        app_id: str,
        headline: str,
        said: str,
        buttons: list[tuple[str, Callable[[], None]]],
        closed: Callable[[], None],
        details: str = "",
        focus: str = "",
        wait: int = 0,
    ) -> None:
        """`focus` names the button that a key presses. With `wait`, no button can be pressed for so many
        milliseconds."""
        self.window = Gtk.Window(title=headline, default_width=360, resizable=bool(details))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{side}")(18)
        top = Gtk.Label(label=headline, wrap=True, xalign=0)
        top.add_css_class("title-3")
        box.append(top)
        if said:
            box.append(Gtk.Label(label=said, wrap=True, xalign=0, max_width_chars=40))
        row = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        if details:
            text = Gtk.TextView(editable=False, monospace=True, cursor_visible=False)
            text.get_buffer().set_text(details)
            scrolled = Gtk.ScrolledWindow(child=text, min_content_height=240, vexpand=True)
            scrolled.set_visible(False)
            box.append(scrolled)
            unfold = Gtk.Button(label="Details")
            unfold.connect("clicked", lambda _: scrolled.set_visible(not scrolled.get_visible()))
            row.append(unfold)
        made = {}
        for words, then in buttons:
            button = made[words] = Gtk.Button(label=words, sensitive=not wait)
            button.connect("clicked", lambda _, then=then: then())
            row.append(button)
        box.append(row)
        self.window.set_child(box)
        self.window.connect("close-request", lambda _: closed() or True)
        self.window.connect("map", self._named, app_id)
        self.window.present()
        self.waiting = GLib.timeout_add(wait, self._ready, made, focus) if wait else 0
        if focus and not wait:
            made[focus].grab_focus()

    def _named(self, window: Gtk.Window, app_id: str) -> None:
        surface = window.get_surface()
        if isinstance(surface, GdkWayland.WaylandToplevel):
            surface.set_application_id(app_id)

    def _ready(self, made: dict[str, Gtk.Button], focus: str) -> bool:
        self.waiting = 0
        for button in made.values():
            button.set_sensitive(True)
        if focus:
            made[focus].grab_focus()
        return False

    def destroy(self) -> None:
        if self.waiting:
            GLib.source_remove(self.waiting)
            self.waiting = 0
        self.window.destroy()


class Answering:
    """Whether the app comes to what the person does. A question goes after input, never else: an app that
    nobody touches costs nothing. `send` sends it, `late` and `back` say that the answer is overdue or has
    come after all, `timer` starts a one-shot timer and gives what ends it."""

    SECONDS = 5

    def __init__(
        self,
        send: Callable[[int], None],
        late: Callable[[], None],
        back: Callable[[], None],
        timer: Callable[[int, Callable[[], None]], Callable[[], None]],
    ) -> None:
        self.send, self.late, self.back = send, late, back
        self.timer = timer
        self.number = 0
        self.asked = False
        self.more = False
        self.stop_timer: Callable[[], None] | None = None

    def input(self) -> None:
        """The person did something, and it has been sent."""
        if self.asked:
            self.more = True
        else:
            self._ask()

    def _ask(self) -> None:
        self.number += 1
        self.asked, self.more = True, False
        self.send(self.number)
        self.wait()

    def wait(self) -> None:
        """Gives the app its five seconds, anew."""
        self._stop()
        self.stop_timer = self.timer(self.SECONDS, self._overdue)

    def _overdue(self) -> None:
        self.stop_timer = None
        self.late()

    def _stop(self) -> None:
        if self.stop_timer:
            self.stop_timer()
            self.stop_timer = None

    def answered(self, number: int) -> None:
        if not self.asked or number != self.number:
            return
        self.quiet(keep=self.more)

    def quiet(self, keep: bool = False) -> None:
        """Forgets the question: it is answered, or the window is out of sight."""
        self._stop()
        self.asked = False
        self.back()
        if keep:
            self._ask()
