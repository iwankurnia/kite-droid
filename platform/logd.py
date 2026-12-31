#!/usr/bin/env python3
"""Listens for Android's log messages and writes them as text, while a command runs.

Without somebody on /dev/socket/logdw every message is lost, crash reasons included (T6). One thread only
takes messages off the socket and another writes them, so that a burst is not dropped while the writer waits
for the disk or the screen. A message is liblog's `android_log_header_t` (log buffer, thread, time; 11 bytes)
followed by the priority, the tag and the text, each of the two ending with a zero.

    logd.py [--level W] [--file all.log] -- command ...
"""

import argparse
import contextlib
import os
import queue
import selectors
import signal
import socket
import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

SOCKET = Path("/dev/socket/logdw")
HEADER_SIZE = 11
# The buffers that hold numbers, not text: events, statistics, security.
BINARY_BUFFERS = (2, 5, 6)
# android_LogPriority, from 0; the last one is "silent" and is never sent.
LEVELS = "??VDIWEF"
LARGEST_MESSAGE = 8192
RECEIVE_BUFFER = 1 << 23


@dataclass(frozen=True)
class Entry:
    level: str
    tag: str
    text: str

    def lines(self) -> str:
        return "".join(f"{self.level} {self.tag}: {line}\n" for line in self.text.splitlines() or [""])


def parse(message: bytes) -> Entry | None:
    """The entry in one datagram, or nothing for a binary or cut one."""
    if len(message) <= HEADER_SIZE or message[0] in BINARY_BUFFERS:
        return None
    priority = message[HEADER_SIZE]
    tag, _, rest = message[HEADER_SIZE + 1 :].partition(b"\0")
    text = rest.split(b"\0", 1)[0].decode(errors="replace").rstrip()
    return Entry(LEVELS[priority] if priority < len(LEVELS) else "?", tag.decode(errors="replace"), text)


def at_least(level: str, wanted: str) -> bool:
    order = "?VDIWEF"
    return order.index(level) >= order.index(wanted)


class Listener:
    """Receives at `path` and hands every entry to `write`, from its own two threads."""

    def __init__(
        self, write: Callable[[Entry], None], path: Path = SOCKET, ready: socket.socket | None = None
    ) -> None:
        """`ready` is a socket that somebody else has bound, such as a box's."""
        self.write = write
        self.path = None if ready else path
        self.socket = ready or self.bind(path)
        self.socket.setblocking(False)
        # Written to when it is time to stop: the receiver then takes what is there and ends.
        self.stop_reading, self.stop_writing = os.pipe()
        self.entries: queue.SimpleQueue[Entry | None] = queue.SimpleQueue()
        self.threads = [
            threading.Thread(target=target, daemon=True) for target in (self.receive, self.pass_on)
        ]
        for thread in self.threads:
            thread.start()

    @staticmethod
    def bind(path: Path) -> socket.socket:
        bound = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        bound.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, RECEIVE_BUFFER)
        path.unlink(missing_ok=True)
        bound.bind(str(path))
        path.chmod(0o666)
        return bound

    def drain(self) -> None:
        with contextlib.suppress(BlockingIOError):
            while True:
                if entry := parse(self.socket.recv(LARGEST_MESSAGE)):
                    self.entries.put(entry)

    def receive(self) -> None:
        with selectors.DefaultSelector() as waiting:
            waiting.register(self.socket, selectors.EVENT_READ)
            waiting.register(self.stop_reading, selectors.EVENT_READ)
            stopping = False
            while not stopping:
                stopping = any(key.fd == self.stop_reading for key, _ in waiting.select())
                self.drain()
        self.entries.put(None)

    def pass_on(self) -> None:
        while entry := self.entries.get():
            self.write(entry)

    def close(self) -> None:
        """Writes what has arrived, then stops."""
        os.write(self.stop_writing, b".")
        for thread in self.threads:
            thread.join()
        self.socket.close()
        os.close(self.stop_reading)
        os.close(self.stop_writing)
        if self.path:
            self.path.unlink(missing_ok=True)


def run(command: list[str], write: Callable[[Entry], None], path: Path = SOCKET) -> int:
    """Runs the command with its log listened to; gives its exit code, 128 and the signal if one ended it."""
    listener = Listener(write, path)
    before = {}
    try:
        child = subprocess.Popen(command)
        # As the first process of a container, this one must pass on what is meant to end the program.
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            before[number] = signal.signal(number, lambda received, frame: child.send_signal(received))
        code = child.wait()
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)
        listener.close()
    return code if code >= 0 else 128 - code


def main(words: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--level", default="W", choices=list("VDIWEF"), help="the least shown on the screen")
    parser.add_argument("--file", type=Path, help="gets every message, whatever the level")
    parser.add_argument("--socket", type=Path, default=SOCKET)
    parser.add_argument("command", nargs="+")
    arguments = parser.parse_args(words)
    everything = arguments.file.open("w", encoding="utf-8", buffering=1) if arguments.file else None

    def write(entry: Entry) -> None:
        if everything:
            everything.write(entry.lines())
        if at_least(entry.level, arguments.level):
            sys.stderr.write(entry.lines())
            sys.stderr.flush()

    try:
        return run(arguments.command, write, arguments.socket)
    finally:
        if everything:
            everything.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
