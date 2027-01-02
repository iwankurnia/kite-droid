"""The network of an app's box: `pasta` gives it one, and rules in the box keep the computer itself out of
reach. docs/security.md says what that closes and what it does not.

`pasta` makes its connections from the computer, so whatever the computer can reach, the app could: its own
services by any of its addresses. Its options close the way to its loopback. The rest is closed by rules of
`nftables` in the box's network space, which the app can neither change nor read.
"""

import ctypes
import functools
import os
import shutil
import signal
import socket
import struct
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from . import box_inside
from .paths import Problem
from .ready import readable

# What the app sees instead of the computer's own name, addresses and router. Private and documentation
# ranges that no home network is likely to use.
INTERFACE = "wlan0"
ADDRESS = ("10.233.107.15", "2001:db8:6b64::15")
GATEWAY = ("10.233.107.2", "2001:db8:6b64::2")
# Link-local addresses are those of the computer's neighbours and of its own interfaces, and the addresses
# that a rented machine asks for its secrets.
LINK_LOCAL = ("169.254.0.0/16", "fe80::/10")
# Addresses that mean "this computer" to whoever gets them. An app can send to them by its interface too.
OWN = ("127.0.0.0/8, 0.0.0.0/8", "::1, ::, ::ffff:0:0/96")
READY_SECONDS = 10

_PR_SET_PDEATHSIG = 1
_RTM_NEWADDR, _RTM_GETADDR, _RTM_NEWROUTE, _RTM_GETROUTE = 20, 22, 24, 26
_NLMSG_ERROR, _NLMSG_DONE = 2, 3
_NLM_REQUEST_DUMP = 0x301
_IFA_ADDRESS, _IFA_LOCAL = 1, 2
_RTA_OIF, _RTA_TABLE = 4, 15
_MAIN_TABLE, _UNICAST = 254, 1
# Link, IPv4 and IPv6 addresses, IPv4 and IPv6 routes.
_CHANGES = 0x1 | 0x10 | 0x100 | 0x40 | 0x400


def tool(name: str) -> str | None:
    """Where the program is; a person's PATH may lack the folders of the system's own."""
    return shutil.which(name) or shutil.which(name, path="/usr/sbin:/sbin:/usr/bin")


def has_rules() -> bool:
    try:
        ctypes.CDLL(box_inside.NFTABLES)
    except OSError:
        return False
    return True


def missing() -> str:
    """What keeps apps from a network here, in words for a person, or nothing."""
    program = tool("pasta")
    if not program:
        return "pasta is missing: install the package `passt`"
    if not has_rules():
        return "nftables is missing: install the package `nftables`"
    try:
        closed_ways(program)
    except Problem as problem:
        return str(problem)
    return ""


def available() -> bool:
    return not missing()


def _dump(kind: int, expected: int) -> Iterable[bytes]:
    """The messages with which the kernel answers a question about all of something."""
    with socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, socket.NETLINK_ROUTE) as link:
        link.settimeout(READY_SECONDS)
        link.bind((0, 0))
        link.send(struct.pack("=IHHIIBxxx", 20, kind, _NLM_REQUEST_DUMP, 1, 0, socket.AF_UNSPEC))
        while True:
            data = link.recv(65536)
            while len(data) >= 16:
                length, got = struct.unpack_from("=IH", data)
                if got == _NLMSG_DONE:
                    return
                if got == _NLMSG_ERROR or length < 16:
                    # Never half an answer: what is not in it would stay open to apps.
                    raise OSError("the kernel did not say how this computer's network is")
                if got == expected:
                    yield data[16:length]
                data = data[(length + 3) & ~3 :]


def _attributes(data: bytes) -> dict[int, bytes]:
    found = {}
    while len(data) >= 4:
        length, kind = struct.unpack_from("=HH", data)
        if length < 4:
            break
        found[kind] = data[4:length]
        data = data[(length + 3) & ~3 :]
    return found


def computers_addresses() -> set[tuple[int, bytes]]:
    """Every address of every interface of this computer: (family, bytes)."""
    found = set()
    for message in _dump(_RTM_GETADDR, _RTM_NEWADDR):
        family = message[0]
        attributes = _attributes(message[8:])
        # On a line with two ends, the local one is the computer's.
        for kind in (_IFA_LOCAL, _IFA_ADDRESS):
            if kind in attributes:
                found.add((family, attributes[kind]))
                break
    return found


def default_interfaces() -> list[str]:
    """Where the computer sends what is for nobody near: nothing means no connection."""
    found = []
    for message in _dump(_RTM_GETROUTE, _RTM_NEWROUTE):
        _, length, _, _, table, _, _, kind = message[:8]
        attributes = _attributes(message[12:])
        if _RTA_TABLE in attributes:
            table = struct.unpack("=I", attributes[_RTA_TABLE])[0]
        if length or table != _MAIN_TABLE or kind != _UNICAST or _RTA_OIF not in attributes:
            continue
        try:
            found.append(socket.if_indextoname(struct.unpack("=I", attributes[_RTA_OIF])[0]))
        except OSError:
            continue
    return found


def changes() -> socket.socket:
    """A socket that becomes readable when an interface, an address or a route changes. Read it empty."""
    link = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW | socket.SOCK_NONBLOCK, socket.NETLINK_ROUTE)
    link.bind((0, _CHANGES))
    return link


def rules(addresses: Iterable[tuple[int, bytes]]) -> str:
    """What `nft` is told, inside the box's network space. Its own loopback stays its own."""
    by_family: dict[int, list[str]] = {socket.AF_INET: [], socket.AF_INET6: []}
    for family, raw in sorted(addresses):
        if family in by_family:
            by_family[family].append(socket.inet_ntop(family, raw))
    # What is added and deleted again is there to be deleted, whether it was or not.
    lines = ["add table inet kd", "delete table inet kd", "add table inet kd"]
    lines.append("add chain inet kd out { type filter hook output priority 0; }")
    lines.append('add rule inet kd out oif "lo" accept')
    for family, word, link_local in ((socket.AF_INET, "ip", 0), (socket.AF_INET6, "ip6", 1)):
        lines.append(f"add rule inet kd out {word} daddr {{ {OWN[link_local]} }} reject")
        if by_family[family]:
            lines.append(f"add rule inet kd out {word} daddr {{ {', '.join(by_family[family])} }} reject")
        # Not ICMPv6 as a whole: the box finds its gateway by it.
        lines.append(
            f"add rule inet kd out {word} daddr {LINK_LOCAL[link_local]} meta l4proto {{ tcp, udp }} reject"
        )
    lines.append("add rule inet kd out ip6 daddr fe80::/10 icmpv6 type echo-request drop")
    # What is sent to many comes back to the computer's own listeners too.
    lines.append("add rule inet kd out ip daddr { 224.0.0.0/4, 255.255.255.255 } meta l4proto udp reject")
    lines.append("add rule inet kd out ip6 daddr ff00::/8 meta l4proto udp reject")
    return "\n".join(lines) + "\n"


def current_rules() -> str:
    return rules(computers_addresses())


def _die_with_us() -> None:
    ctypes.CDLL(None).prctl(_PR_SET_PDEATHSIG, signal.SIGKILL)


@functools.lru_cache(maxsize=16)
def _asked(program: str, changed: int, words: tuple[str, ...]) -> bool:
    """`changed` is the program's time, so that an update is asked anew. It reads its words in order: one
    that it does not know ends it before `--version` does."""
    command = [program, *words, "--version"]
    try:
        done = subprocess.run(command, capture_output=True, env={}, timeout=READY_SECONDS, check=False)
    except (subprocess.TimeoutExpired, OSError) as error:
        raise Problem(f"pasta did not say what it can do ({error}), so apps get no network") from error
    return done.returncode == 0


def knows(program: str, *words: str) -> bool:
    return _asked(program, os.stat(program).st_mtime_ns, words)


def closed_ways(program: str) -> list[str]:
    """The options that keep the computer's loopback from being reached by the address of the box's gateway.
    T244: Ubuntu 24.04's pasta has no `--map-…` options and refuses to start with them. There the older
    `--no-map-gw` closes the same way, and what `--map-guest-addr` switches off came with that option."""
    words = []
    for option in (["--no-map-gw"], ["--map-host-loopback", "none"]):
        if knows(program, *option):
            words += option
    if not words:
        raise Problem(
            "this pasta has no option that keeps apps away from this computer's own services, so apps get"
            " no network: install a newer `passt`"
        )
    if knows(program, "--map-guest-addr", "none"):
        words += ["--map-guest-addr", "none"]
    return words


def command(program: str, pid: int, userns: str, pidfile: Path) -> list[str]:
    """`pid` is a process in the box's network space, `userns` the user space that owns it."""
    words = [program, "--foreground", "--quiet", "--config-net", "--pid", str(pidfile)]
    words += ["--userns", userns, "--netns", f"/proc/{pid}/ns/net", "--no-netns-quit"]
    words += ["--ns-ifname", INTERFACE]
    for address, gateway in zip(ADDRESS, GATEWAY, strict=True):
        words += ["--address", address, "--gateway", gateway]
    words += ["--netmask", "24"]
    # No port either way, and no address that stands for the computer.
    words += ["--tcp-ports", "none", "--udp-ports", "none", "--tcp-ns", "none", "--udp-ns", "none"]
    words += closed_ways(program)
    # Names are asked of the desktop's side (names.py), and addresses are set, not handed out.
    words += ["--no-dhcp", "--no-dhcpv6", "--no-ra"]
    if os.getuid() == 0:
        # Only so in our test containers; pasta would turn itself into "nobody".
        words += ["--runas", "0:0"]
    return words


@dataclass
class Pasta:
    process: subprocess.Popen

    def close(self) -> None:
        """Safe to call twice."""
        self.process.kill()
        self.process.wait()


def start(pid: int, userns: int, folder: Path, **streams) -> Pasta:
    """Gives the network space of `pid` its connection, and returns once it is there. `userns` is an open
    descriptor of the user space that owns it, `folder` one of ours."""
    program = tool("pasta")
    if not program:
        raise Problem("pasta is missing. Install the package `passt`.")
    # pasta writes its number there when it is ready: what can be waited for without asking again and again.
    pidfile = folder / "pasta.ready"
    os.mkfifo(pidfile, 0o600)
    ready = os.open(pidfile, os.O_RDONLY | os.O_NONBLOCK)
    try:
        words = command(program, pid, f"/proc/{os.getpid()}/fd/{userns}", pidfile)
        # The helper has no threads, so what runs between fork and exec is safe.
        process = subprocess.Popen(
            words,
            stdin=subprocess.DEVNULL,
            env={},
            preexec_fn=_die_with_us,  # noqa: PLW1509
            **streams,
        )
        watched = os.pidfd_open(process.pid)
        try:
            heard = readable([ready, watched], READY_SECONDS)
        finally:
            os.close(watched)
        if ready not in heard or not os.read(ready, 32):
            process.kill()
            process.wait()
            raise Problem(
                "The app's network could not be made: pasta ended or did not get ready. The app was not"
                " started; `kite-droid settings network off` starts apps without a network."
            )
    finally:
        os.close(ready)
        pidfile.unlink()
    return Pasta(process)
