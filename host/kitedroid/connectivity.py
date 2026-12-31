"""The computer's connection, as apps are to see it: told by NetworkManager or systemd-networkd where they
are there, and by the routes otherwise. Nothing is asked again and again: the kernel and the bus say when
something has changed.
"""

from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from gi.repository import Gio, GLib

from . import network

# Changes come in bursts; they are looked at once, this long after the first.
SETTLE_MILLISECONDS = 300
# NetworkManager's numbers: full connectivity, and metered for sure or by its guess.
_FULL, _METERED = 4, (1, 3)
_MANAGER = ("org.freedesktop.NetworkManager", "/org/freedesktop/NetworkManager")
_NETWORKD = ("org.freedesktop.network1", "/org/freedesktop/network1")
_SYS = Path("/sys/class/net")


@dataclass(frozen=True)
class State:
    connected: bool = False
    # Only where the desktop says that the internet is there.
    validated: bool = False
    metered: bool = False
    vpn: bool = False
    wifi: bool = False

    def as_dict(self) -> dict[str, bool]:
        return asdict(self)


def _is_wifi(name: str) -> bool:
    return (_SYS / name / "wireless").exists() or (_SYS / name / "phy80211").exists()


def _is_tunnel(name: str) -> bool:
    try:
        kind = (_SYS / name / "uevent").read_text()
    except OSError:
        kind = ""
    return (_SYS / name / "tun_flags").exists() or "DEVTYPE=wireguard" in kind


def judge(routes: list[str], manager: dict, networkd: str | None) -> State:
    """`routes` are the interfaces of the default routes, `manager` NetworkManager's properties (nothing where
    it does not run) and `networkd` systemd-networkd's word."""
    if not routes:
        return State()
    kind = manager.get("PrimaryConnectionType", "")
    vpn = kind in ("vpn", "wireguard", "tun") or any(map(_is_tunnel, routes))
    wifi = kind == "802-11-wireless" or any(map(_is_wifi, routes))
    # NetworkManager's word goes before networkd's: where both run, one of them manages nothing.
    validated = manager["Connectivity"] == _FULL if "Connectivity" in manager else networkd == "online"
    return State(True, validated, manager.get("Metered") in _METERED, vpn, wifi)


class Monitor:
    """Calls `changed` after something of the computer's network has changed; `state` then says how it is.
    `bus` is the system's; nothing there is started by asking."""

    def __init__(self, changed: Callable[[], None], bus: Gio.DBusConnection | None = None) -> None:
        self.changed = changed
        self.timer = 0
        self.link = network.changes()
        when = GLib.IOCondition.IN
        self.watch = GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT_IDLE, self.link.fileno(), when, self._read)
        self.proxies: list[Gio.DBusProxy] = []
        try:
            bus = bus or Gio.bus_get_sync(Gio.BusType.SYSTEM)
            self.proxies = [self._proxy(bus, *_MANAGER, _MANAGER[0]), self._proxy(bus, *_NETWORKD)]
        except GLib.Error:
            # No system bus: the routes still tell.
            pass

    def _proxy(
        self, bus: Gio.DBusConnection, name: str, path: str, interface: str | None = None
    ) -> Gio.DBusProxy:
        interface = interface or f"{name}.Manager"
        flags = Gio.DBusProxyFlags.DO_NOT_AUTO_START
        proxy = Gio.DBusProxy.new_sync(bus, flags, None, name, path, interface, None)
        proxy.connect("g-properties-changed", lambda *_: self._soon())
        proxy.connect("notify::g-name-owner", lambda *_: self._soon())
        return proxy

    def state(self) -> State:
        manager, networkd = {}, None
        if self.proxies:
            first, second = self.proxies
            if first.get_name_owner():
                for name in ("Connectivity", "Metered", "PrimaryConnectionType"):
                    if (value := first.get_cached_property(name)) is not None:
                        manager[name] = value.unpack()
            if second.get_name_owner() and (value := second.get_cached_property("OnlineState")):
                networkd = value.unpack()
        return judge(network.default_interfaces(), manager, networkd)

    def _read(self, *_: object) -> bool:
        try:
            # What changed does not matter: all is looked at anew. A full socket says so once.
            for _ in range(256):
                self.link.recv(65536)
        except OSError:
            pass
        self._soon()
        return True

    def _soon(self) -> None:
        if not self.timer:
            self.timer = GLib.timeout_add(SETTLE_MILLISECONDS, self._settled)

    def _settled(self) -> bool:
        self.timer = 0
        self.changed()
        return False

    def close(self) -> None:
        """Safe to call twice."""
        if self.watch:
            GLib.source_remove(self.watch)
            self.watch = 0
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        self.link.close()
        self.proxies = []
