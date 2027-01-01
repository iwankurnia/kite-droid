"""One app's socket on the GLib main loop: lines and files in, lines out. No thread, and nothing blocks."""

import array
import json
import os
import socket
import traceback
from collections import deque
from collections.abc import Callable

from gi.repository import GLib

from . import messages
from .messages import BadMessage, Message

# What may wait to be sent to an app that does not read, before it is given up.
UNSENT_AT_MOST = 1024 * 1024
# What an app says is read after all else, drawing too: GLib starts nothing of a lower priority while
# something of a higher one is ready, so an app that never stops talking would freeze every window.
READ_LAST = GLib.PRIORITY_DEFAULT_IDLE
# An app that asks for files and does not read must not fill the helper's table of open files.
CARRIED_AT_MOST = 64
ANCILLARY = socket.CMSG_SPACE((messages.FILES_AT_MOST + 1) * array.array("i").itemsize)


class Descriptor:
    """An open file on its way to the app."""

    def __init__(self, handle: int) -> None:
        self.handle = handle

    def fileno(self) -> int:
        return self.handle

    def close(self) -> None:
        if self.handle >= 0:
            os.close(self.handle)
            self.handle = -1


class Connection:
    def __init__(
        self,
        link: socket.socket,
        handle: Callable[[Message], None],
        closed: Callable[[str], None],
    ):
        """`handle` takes over each message with its files, unless it raises `BadMessage`. `closed` is told
        why, once."""
        self.link: socket.socket | None = link
        self.handle = handle
        self.closed = closed
        self.line = bytearray()
        self.files: deque[int] = deque()
        self.unsent = bytearray()
        # Sockets to go with what is unsent: where their message begins in it, and the socket.
        self.sending: deque[tuple[int, socket.socket | Descriptor]] = deque()
        self.writing = 0
        link.setblocking(False)
        self.reading = GLib.unix_fd_add_full(
            READ_LAST, link.fileno(), GLib.IOCondition.IN | GLib.IOCondition.HUP, self._read
        )

    def send(self, message: dict, carried: socket.socket | Descriptor | None = None) -> None:
        """`carried` goes with the message and is closed once it is on its way, or given up."""
        if not self.link:
            if carried:
                carried.close()
            return
        if carried:
            self.sending.append((len(self.unsent), carried))
        self.unsent += json.dumps(message, separators=(",", ":")).encode() + b"\n"
        if len(self.unsent) > UNSENT_AT_MOST:
            self.close("the app does not read")
        elif not self.writing:
            self._write()
        if len(self.sending) > CARRIED_AT_MOST:
            self.close("the app does not take its files")

    def close(self, why: str) -> None:
        if not self.link:
            return
        for source in (self.reading, self.writing):
            if source:
                GLib.source_remove(source)
        self.reading = self.writing = 0
        self.link.close()
        self.link = None
        while self.files:
            os.close(self.files.popleft())
        while self.sending:
            self.sending.popleft()[1].close()
        self.closed(why)

    def _send_some(self) -> int:
        """A socket goes with the first byte of its message: a send ends before the next such byte."""
        if not self.sending:
            return self.link.send(self.unsent, socket.MSG_NOSIGNAL)
        at, one = self.sending[0]
        if at > 0:
            return self.link.send(memoryview(self.unsent)[:at], socket.MSG_NOSIGNAL)
        end = self.sending[1][0] if len(self.sending) > 1 else len(self.unsent)
        rights = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", [one.fileno()]))]
        sent = self.link.sendmsg([memoryview(self.unsent)[:end]], rights, socket.MSG_NOSIGNAL)
        self.sending.popleft()
        one.close()
        return sent

    def _write(self, *_: object) -> bool:
        try:
            sent = self._send_some()
        except BlockingIOError:
            sent = 0
        except OSError as error:
            self.writing = 0
            self.close(f"cannot send: {error.strerror}")
            return False
        del self.unsent[:sent]
        self.sending = deque((at - sent, one) for at, one in self.sending)
        if not self.unsent:
            self.writing = 0
            return False
        if not self.writing:
            self.writing = GLib.unix_fd_add_full(
                GLib.PRIORITY_DEFAULT, self.link.fileno(), GLib.IOCondition.OUT, self._write
            )
        return True

    def _read(self, *_: object) -> bool:
        """One piece at a time, so that an app that talks without end does not hold up the others."""
        try:
            data, ancillary, flags, _ = self.link.recvmsg(
                messages.LINE_AT_MOST, ANCILLARY, socket.MSG_CMSG_CLOEXEC
            )
            for level, kind, content in ancillary:
                if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                    received = array.array("i")
                    received.frombytes(content[: len(content) - len(content) % received.itemsize])
                    self.files.extend(received)
            if flags & socket.MSG_CTRUNC or len(self.files) > messages.FILES_AT_MOST:
                raise BadMessage("too many files")
            if not data:
                self.reading = 0
                self.close("the app closed it")
                return False
            self.line += data
            self._take_lines()
        except BlockingIOError:
            pass
        except (BadMessage, OSError) as error:
            self.reading = 0
            self.close(str(error))
            return False
        except Exception as error:  # noqa: BLE001
            # A fault of ours: GLib would go on with a connection that nobody reads any more.
            traceback.print_exc()
            self.reading = 0
            self.close(f"fault: {error!r}")
            return False
        return self.link is not None

    def _take_lines(self) -> None:
        while self.link and (end := self.line.find(b"\n")) >= 0:
            line = bytes(self.line[:end])
            del self.line[: end + 1]
            message = messages.parse(line, self.files)
            if message is None:
                continue
            try:
                self.handle(message)
            except Exception:
                message.close()
                raise
        if len(self.line) > messages.LINE_AT_MOST:
            raise BadMessage("a line that is too long")
        # Files arrive with the first byte of their line, so none may be left once every line is whole.
        if not self.line and self.files:
            raise BadMessage("files that belong to no line")
