"""Whether the desktop is dark, and how large it wants its text: told when either changes, never polled."""

from collections.abc import Callable

from gi.repository import Gio, GLib, Gtk

PORTAL = "org.freedesktop.portal.Desktop"
PLACE = "/org/freedesktop/portal/desktop"
SETTINGS = "org.freedesktop.portal.Settings"
APPEARANCE = "org.freedesktop.appearance"
DARK = 1  # color-scheme's number for "prefer dark"
NORMAL_DPI = 96 * 1024


class Theme:
    def __init__(self) -> None:
        self.listeners: list[Callable[[], None]] = []
        self.scheme = 0
        self.settings = Gtk.Settings.get_default()
        self.settings.connect("notify::gtk-xft-dpi", lambda *_: self._tell())
        self.settings.connect("notify::gtk-application-prefer-dark-theme", lambda *_: self._tell())
        # The portal is where a desktop says it; without one, GTK's own setting is all there is.
        try:
            self.portal = Gio.DBusProxy.new_for_bus_sync(
                Gio.BusType.SESSION, Gio.DBusProxyFlags.NONE, None, PORTAL, PLACE, SETTINGS, None
            )
            self.portal.connect("g-signal", self._signal)
            answer = self.portal.call_sync(
                "Read", GLib.Variant("(ss)", (APPEARANCE, "color-scheme")), Gio.DBusCallFlags.NONE, 2000, None
            )
            self.scheme = answer.unpack()[0]
        except GLib.Error:
            self.portal = None

    @property
    def dark(self) -> bool:
        return self.scheme == DARK or bool(self.settings.props.gtk_application_prefer_dark_theme)

    @property
    def font(self) -> float:
        dpi = self.settings.props.gtk_xft_dpi
        # What Android's own settings offer lies within this.
        return round(min(max(dpi / NORMAL_DPI, 0.5), 2.0), 2) if dpi > 0 else 1.0

    def _signal(self, _: object, __: str, signal: str, given: GLib.Variant) -> None:
        if signal != "SettingChanged":
            return
        space, key, value = given.unpack()
        if (space, key) == (APPEARANCE, "color-scheme"):
            self.scheme = value
            self._tell()

    def _tell(self) -> None:
        for listener in list(self.listeners):
            listener()
