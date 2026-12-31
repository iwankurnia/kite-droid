"""Answers an app's questions for names with the desktop's resolver: Android's C library sends them to
/dev/socket/dnsproxyd, which on a phone is netd.

The app feeds the socket, so what it may send, how many questions may be open and how long one may take are
bounded, and nothing here waits for an answer. Names by which the computer knows itself and its neighbourhood
are not answered, and no answer holds an address of the computer's own.
"""

import ipaddress
import socket
import struct
from collections.abc import Callable

from gi.repository import Gio, GLib

from . import network

# The longest question: the command's words and a name of 253.
LONGEST = 1024
OPEN_AT_MOST = 16
SECONDS = 10
ADDRESSES_AT_MOST = 32
# netdb.h of Android's C library, and the codes of netd's answers.
EAI_AGAIN, EAI_FAIL, EAI_NODATA, EAI_NONAME, EAI_SERVICE = 2, 4, 7, 8, 9
_RESULT, _FAILED = b"222\0", b"401\0"
_STREAM, _DGRAM = (socket.SOCK_STREAM, socket.IPPROTO_TCP), (socket.SOCK_DGRAM, socket.IPPROTO_UDP)
# Lowest priority, as for all that an app feeds: it never holds up drawing.
_LATE = GLib.PRIORITY_DEFAULT_IDLE

Answer = Callable[[list[str] | int], None]


# Where Android's web view describes a page's forms, to be told what each field is for. We found no setting
# that stops it, so the name is not answered, to any app.
CALLS_HOME = ("content-autofill.googleapis.com",)


def refused(name: str, own: str) -> bool:
    """CALLS_HOME, and names that say something of this computer or of those next to it: single words
    (the hosts file, the router's names), what mDNS answers, `_gateway` and its like, and the computer's
    own name."""
    return (
        name.lower().rstrip(".") in CALLS_HOME
        or "." not in name
        or name.startswith("_")
        or name.endswith((".local", ".localdomain"))
        or name in (own, f"{own}.lan", f"{own}.home")
    )


def public(address: str, computers: set[tuple[int, bytes]]) -> bool:
    """May the app be told this address?"""
    found = ipaddress.ip_address(address)
    found = getattr(found, "ipv4_mapped", None) or found
    family = socket.AF_INET if found.version == 4 else socket.AF_INET6
    return (
        not (found.is_loopback or found.is_unspecified or found.is_link_local or found.is_multicast)
        and (family, found.packed) not in computers
    )


def _literal(name: str) -> str | None:
    try:
        return str(ipaddress.ip_address(name))
    except ValueError:
        return None


def resolve(name: str, family: int, cancel: Gio.Cancellable, done: Answer) -> None:
    """Asks the desktop's resolver, which answers on the main loop."""
    flags = {
        socket.AF_INET: Gio.ResolverNameLookupFlags.IPV4_ONLY,
        socket.AF_INET6: Gio.ResolverNameLookupFlags.IPV6_ONLY,
    }.get(family, Gio.ResolverNameLookupFlags.DEFAULT)

    def finished(resolver: Gio.Resolver, result: Gio.AsyncResult) -> None:
        try:
            found = resolver.lookup_by_name_with_flags_finish(result)
        except GLib.Error as error:
            temporary = error.matches(Gio.resolver_error_quark(), Gio.ResolverError.TEMPORARY_FAILURE)
            done(EAI_AGAIN if temporary else EAI_NODATA)
        else:
            done([address.to_string() for address in found])

    Gio.Resolver.get_default().lookup_by_name_with_flags_async(name, flags, cancel, finished)


def reply(found: list[str] | int, port: int, socktype: int) -> bytes:
    """As netd sends it."""
    if isinstance(found, int):
        return _FAILED + struct.pack(">II", 4, found)
    kinds = [kind for kind in (_STREAM, _DGRAM) if socktype in (0, kind[0])] or [(socktype, 0)]
    out = _RESULT
    for address in found[:ADDRESSES_AT_MOST]:
        if ":" in address:
            family = socket.AF_INET6
            raw = struct.pack("=H", family) + struct.pack(">HI", port, 0)
            raw += socket.inet_pton(family, address) + bytes(4)
        else:
            family = socket.AF_INET
            raw = struct.pack("=H", family) + struct.pack(">H", port)
            raw += socket.inet_aton(address) + bytes(8)
        for kind, protocol in kinds:
            out += struct.pack(">IIIIII", 1, 0, family, kind, protocol, len(raw)) + raw + bytes(4)
    return out + bytes(4)


class _Question:
    def __init__(self, server: "Server", link: socket.socket) -> None:
        self.server, self.link = server, link
        self.said = b""
        self.cancel = Gio.Cancellable()
        link.setblocking(False)
        when = GLib.IOCondition.IN | GLib.IOCondition.HUP
        self.watch = GLib.unix_fd_add_full(_LATE, link.fileno(), when, self._read)
        self.timer = GLib.timeout_add_seconds(SECONDS, self._late)

    def _read(self, *_: object) -> bool:
        try:
            piece = self.link.recv(LONGEST)
        except BlockingIOError:
            return True
        except OSError:
            piece = b""
        self.said += piece
        if not piece or len(self.said) > LONGEST:
            self.watch = 0
            self.close()
            return False
        if not self.said.endswith(b"\0"):
            return True
        self.watch = 0
        self._ask(self.said[:-1])
        return False

    def _ask(self, said: bytes) -> None:
        # getaddrinfo NAME SERVICE FLAGS FAMILY SOCKTYPE PROTOCOL NETWORK
        words = said.decode("ascii", errors="replace").split(" ")
        try:
            command, name, service = words[:3]
            family, socktype = int(words[4]), int(words[5])
        except (ValueError, IndexError):
            self.answer(EAI_FAIL)
            return
        # Questions of other kinds, such as the name of an address, are not answered.
        if command != "getaddrinfo":
            self.answer(EAI_FAIL)
            return
        if service == "^":
            port = 0
        elif service.isascii() and service.isdigit() and int(service) < 65536:
            port = int(service)
        else:
            self.answer(EAI_SERVICE)
            return
        name = name.lower().removesuffix(".")

        def done(found: list[str] | int) -> None:
            if not isinstance(found, int):
                computers = network.computers_addresses()
                found = [one for one in found if public(one.partition("%")[0], computers)] or EAI_NODATA
            self.answer(found, port, socktype)

        loopback = {socket.AF_INET: ["127.0.0.1"], socket.AF_INET6: ["::1"]}.get(family, ["127.0.0.1", "::1"])
        if literal := _literal(name):
            # The app knows it already.
            self.answer([literal], port, socktype)
        elif name == "localhost" or name.endswith(".localhost"):
            # The box's own.
            self.answer(loopback, port, socktype)
        elif len(name) > 253 or not name.isprintable() or refused(name, socket.gethostname().lower()):
            self.answer(EAI_NODATA)
        else:
            self.server.resolve(name, family, self.cancel, done)

    def answer(self, found: list[str] | int, port: int = 0, socktype: int = 0) -> None:
        if self.link.fileno() < 0:
            return
        try:
            # An answer fits into a socket's buffer; one who does not read it is not waited for.
            self.link.send(reply(found, port, socktype))
        except OSError:
            pass
        self.close()

    def _late(self) -> bool:
        self.timer = 0
        self.answer(EAI_AGAIN)
        return False

    def close(self) -> None:
        """Safe to call twice."""
        self.cancel.cancel()
        if self.watch:
            GLib.source_remove(self.watch)
            self.watch = 0
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        self.link.close()
        self.server.open.discard(self)


class Server:
    """The questions of one app, from its box's `listening` socket."""

    def __init__(self, listening: socket.socket, resolve: Callable = resolve) -> None:
        self.listening, self.resolve = listening, resolve
        self.open: set[_Question] = set()
        listening.setblocking(False)
        self.watch = GLib.unix_fd_add_full(_LATE, listening.fileno(), GLib.IOCondition.IN, self._accept)

    def _accept(self, *_: object) -> bool:
        try:
            link, _ = self.listening.accept()
        except OSError:
            return True
        if len(self.open) >= OPEN_AT_MOST:
            # The library takes it for a failure to resolve.
            link.close()
        else:
            self.open.add(_Question(self, link))
        return True

    def close(self) -> None:
        """Safe to call twice. The socket stays its owner's."""
        if self.watch:
            GLib.source_remove(self.watch)
            self.watch = 0
        for question in list(self.open):
            question.close()
