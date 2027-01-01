"""What the computer says: that memory is short, and whether it runs on a battery or saves power. By notice
alone, never by looking again and again."""

import os
import sys
from collections.abc import Callable

from gi.repository import Gio, GLib

from .life_rules import Power

PRESSURE = "/proc/pressure/memory"
# Processes waited for memory for 200 ms of 2 s. A person without special rights may ask for whole windows
# of 2 s only.
TRIGGER = b"some 200000 2000000\0"
UPOWER = ("org.freedesktop.UPower", "/org/freedesktop/UPower", "org.freedesktop.UPower")
BATTERY = (UPOWER[0], "/org/freedesktop/UPower/devices/DisplayDevice", "org.freedesktop.UPower.Device")
DISCHARGING = 2
LOGIND = ("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager")


class Pressure:
    """Calls `short` while memory is short, at most once in 2 s. Where the kernel gives no such notice, it
    says so once and never calls."""

    def __init__(self, short: Callable[[], None], path: str = "") -> None:
        self.short = short
        self.fd = -1
        self.watch = 0
        try:
            self.fd = os.open(path or PRESSURE, os.O_RDWR | os.O_NONBLOCK)
            os.write(self.fd, TRIGGER)
        except OSError as error:
            print(f"kite-droidd: no notice of short memory here: {error.strerror}", file=sys.stderr)
            self.close()
            return
        when = GLib.IOCondition.PRI | GLib.IOCondition.ERR
        self.watch = GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, self.fd, when, self._told)

    def _told(self, _: int, condition: GLib.IOCondition) -> bool:
        if condition & GLib.IOCondition.ERR:
            self.watch = 0
            self.close()
            return False
        self.short()
        return True

    def close(self) -> None:
        if self.watch:
            GLib.source_remove(self.watch)
            self.watch = 0
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1


def power_of(on_battery: bool, saving: bool) -> Power:
    if saving:
        return Power.SAVING
    return Power.BATTERY if on_battery else Power.MAINS


class Idle:
    """Whether the person is away, as logind says it from what the desktop tells it. Where there is no such
    word, they are not: a job that waits for that waits for its deadline."""

    def __init__(self, changed: Callable[[], None]) -> None:
        self.changed = changed
        self.idle = False
        self.manager: Gio.DBusProxy | None = None
        try:
            self.manager = Gio.DBusProxy.new_for_bus_sync(
                Gio.BusType.SYSTEM, Gio.DBusProxyFlags.DO_NOT_AUTO_START, None, *LOGIND, None
            )
        except GLib.Error as error:
            print(f"kite-droidd: no word of whether you are away: {error.message}", file=sys.stderr)
            return
        self.watch = self.manager.connect("g-properties-changed", lambda *_: self._look())
        self._look()

    def _look(self) -> None:
        said = self.manager.get_cached_property("IdleHint")
        idle = bool(said and said.unpack())
        if idle != self.idle:
            self.idle = idle
            self.changed()

    def close(self) -> None:
        if self.manager:
            self.manager.disconnect(self.watch)
            self.manager = None


class Supply:
    """Calls `changed` with the computer's `Power` at once and whenever it is another: from the desktop's
    power saving mode and from UPower. A computer that has neither is on the mains."""

    def __init__(
        self, changed: Callable[[Power], None], battery: Callable[[int, bool], None] = lambda *_: None
    ) -> None:
        """`battery` hears the charge in hundredths and whether it is filling, where there is a battery."""
        self.changed = changed
        self.battery = battery
        self.charge: tuple[int, bool] | None = None
        self.on_battery = False
        self.device: Gio.DBusProxy | None = None
        self.told: Power | None = None
        self.saver = Gio.PowerProfileMonitor.dup_default()
        self.saver.connect("notify::power-saver-enabled", lambda *_: self._look())
        self.upower: Gio.DBusProxy | None = None
        try:
            self.upower = Gio.DBusProxy.new_for_bus_sync(
                Gio.BusType.SYSTEM, Gio.DBusProxyFlags.DO_NOT_AUTO_START, None, *UPOWER, None
            )
            self.upower.connect("g-properties-changed", lambda *_: self._look())
            self.device = Gio.DBusProxy.new_for_bus_sync(
                Gio.BusType.SYSTEM, Gio.DBusProxyFlags.DO_NOT_AUTO_START, None, *BATTERY, None
            )
            self.device.connect("g-properties-changed", lambda *_: self._look())
        except GLib.Error as error:
            print(f"kite-droidd: no word of the battery: {error.message}", file=sys.stderr)
        self._look()

    def _look(self) -> None:
        on_battery = self.upower and self.upower.get_cached_property("OnBattery")
        self.on_battery = bool(on_battery and on_battery.unpack())
        now = power_of(self.on_battery, self.saver.get_power_saver_enabled())
        if now is not self.told:
            self.told = now
            self.changed(now)
        self._look_at_the_battery()

    def _look_at_the_battery(self) -> None:
        if not self.device:
            return
        held = {name: self.device.get_cached_property(name) for name in ("IsPresent", "Percentage", "State")}
        if None in held.values() or not held["IsPresent"].unpack():
            return
        now = (round(held["Percentage"].unpack()), held["State"].unpack() != DISCHARGING)
        if now != self.charge:
            self.charge = now
            self.battery(*now)
