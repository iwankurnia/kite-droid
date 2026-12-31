"""A mouse for the hidden desktop: wlroots' virtual pointer protocol, spoken directly.

A headless compositor has no pointer at all, and no packaged tool can hold a button down. Only the few
messages used are here; their numbers come from wayland.xml and wlr-virtual-pointer-unstable-v1.xml.
"""

import socket
import struct
import time

DISPLAY = 1
# Requests and events, by their place in the protocol's definition.
DISPLAY_SYNC, DISPLAY_GET_REGISTRY, DISPLAY_ERROR = 0, 1, 0
REGISTRY_BIND, REGISTRY_GLOBAL, CALLBACK_DONE = 0, 0, 0
MANAGER_CREATE_POINTER = 0
MOTION_ABSOLUTE, BUTTON, FRAME = 1, 2, 4
AXIS_SOURCE, AXIS_DISCRETE = 5, 7
VERTICAL, WHEEL = 0, 0
LEFT_BUTTON = 0x110  # BTN_LEFT, linux/input-event-codes.h
MANAGER = "zwlr_virtual_pointer_manager_v1"


def text(value: str) -> bytes:
    """A string as Wayland sends it: its length with the closing zero, then itself, padded to four bytes."""
    data = value.encode() + b"\0"
    return struct.pack("=I", len(data)) + data + b"\0" * (-len(data) % 4)


class Pointer:
    def __init__(self, path: str, timeout: float = 10):
        self.connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.connection.settimeout(timeout)
        self.connection.connect(path)
        self.unread = b""
        self.last_id = DISPLAY
        self.offered: dict[str, int] = {}
        self.registry = self._new_id()
        self._send(DISPLAY, DISPLAY_GET_REGISTRY, struct.pack("=I", self.registry))
        self._roundtrip()
        if MANAGER not in self.offered:
            raise OSError(f"the compositor at {path} does not offer {MANAGER}")
        manager = self._new_id()
        bound = struct.pack("=I", self.offered[MANAGER]) + text(MANAGER) + struct.pack("=II", 1, manager)
        self._send(self.registry, REGISTRY_BIND, bound)
        self.pointer = self._new_id()
        # Seat 0 means: whichever the compositor likes.
        self._send(manager, MANAGER_CREATE_POINTER, struct.pack("=II", 0, self.pointer))
        self._roundtrip()

    def move(self, x: int, y: int, width: int, height: int) -> None:
        """To the place (x, y) of a screen of the given size."""
        self._pointer_event(MOTION_ABSOLUTE, struct.pack("=IIIII", self._now(), x, y, width, height))

    def button(self, pressed: bool) -> None:
        self._pointer_event(BUTTON, struct.pack("=III", self._now(), LEFT_BUTTON, int(pressed)))

    def wheel(self, notches: int) -> None:
        """Turns the wheel, down when positive, one notch at a time."""
        for _ in range(abs(notches)):
            way = 1 if notches > 0 else -1
            self._send(self.pointer, AXIS_SOURCE, struct.pack("=I", WHEEL))
            turned = struct.pack("=IIii", self._now(), VERTICAL, way * 15 * 256, way)
            self._pointer_event(AXIS_DISCRETE, turned)

    def close(self) -> None:
        self.connection.close()

    def _pointer_event(self, opcode: int, arguments: bytes) -> None:
        self._send(self.pointer, opcode, arguments)
        self._send(self.pointer, FRAME, b"")
        self._roundtrip()

    @staticmethod
    def _now() -> int:
        return time.monotonic_ns() // 1_000_000 % 2**32

    def _new_id(self) -> int:
        self.last_id += 1
        return self.last_id

    def _send(self, object_id: int, opcode: int, arguments: bytes) -> None:
        size = 8 + len(arguments)
        self.connection.sendall(struct.pack("=II", object_id, size << 16 | opcode) + arguments)

    def _receive(self, size: int) -> bytes:
        while len(self.unread) < size:
            data = self.connection.recv(4096)
            if not data:
                raise OSError("the compositor closed the connection")
            self.unread += data
        wanted, self.unread = self.unread[:size], self.unread[size:]
        return wanted

    def _roundtrip(self) -> None:
        """Returns once the compositor has dealt with everything sent so far."""
        callback = self._new_id()
        self._send(DISPLAY, DISPLAY_SYNC, struct.pack("=I", callback))
        while True:
            object_id, word = struct.unpack("=II", self._receive(8))
            opcode, body = word & 0xFFFF, self._receive((word >> 16) - 8)
            if object_id == DISPLAY and opcode == DISPLAY_ERROR:
                _, code, length = struct.unpack_from("=III", body)
                raise OSError(f"the compositor refused: {body[12 : 11 + length].decode()} (code {code})")
            if object_id == callback and opcode == CALLBACK_DONE:
                return
            if object_id == self.registry and opcode == REGISTRY_GLOBAL:
                name, length = struct.unpack_from("=II", body)
                self.offered[body[8 : 7 + length].decode()] = name
