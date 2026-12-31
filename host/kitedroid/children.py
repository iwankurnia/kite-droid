"""An app's second processes, each in a box of its own with even less than the app's. For now that is the
web view's drawing process.

The app is not trusted. All it says is that it wants one more: what runs, with which files and within which
limits is settled here. A drawing process gets Android and the web view's package, a socket to the app that
asked, and nothing else: no network, no folder that lasts, no socket of the desktop's side, no graphics
chip. It works on whatever a web page sends it."""

import contextlib
import dataclasses
import os
import socket
import subprocess
import time
from collections import deque
from collections.abc import Callable

from gi.repository import GLib

from . import box
from .paths import Problem

# The class to run, and its argument before the descriptor's number.
RUN = ("org.kitedroid.Main", "--child")
# The web view starts one, and another when that one has died.
AT_MOST = 2
STARTS = 10
WITHIN_SECONDS = 60
# Its own, and not the app's: a page that fills memory ends its own process, and the app hears of it.
LIMITS = box.Limits(memory=1024**3, processes=200)


def describe(app_box: box.Box) -> box.Box:
    """The drawing process's box, from the app's own: only what is named here is taken over."""
    return box.Box(
        app_box.app,
        system=app_box.system,
        apex=app_box.apex,
        prepared=app_box.prepared,
        jar=app_box.jar,
        libraries=app_box.libraries,
        web=app_box.web,
        package={},
        data=None,
        limits=LIMITS,
    )


@dataclasses.dataclass
class _Child:
    running: box.Running
    output: int
    pidfd: int
    watches: list[int] = dataclasses.field(default_factory=list)


class Children:
    """The second processes of one app. `said` takes what they print, `logged` their log's datagrams."""

    def __init__(
        self,
        description: box.Box,
        said: Callable[[bytes], None],
        logged: Callable[[bytes], None],
        change: Callable[[list[str]], list[str]] = lambda words: words,
    ):
        self.description = describe(description)
        self.said = said
        self.logged = logged
        self.change = change
        self.running: list[_Child] = []
        self.started: deque[float] = deque()

    def start(self) -> socket.socket:
        """One more: the app's end of the socket to it."""
        if not self.description.web:
            raise Problem("there is no web view here")
        if len(self.running) >= AT_MOST:
            raise Problem(f"an app has no more than {AT_MOST} drawing processes at a time")
        now = time.monotonic()
        while self.started and self.started[0] < now - WITHIN_SECONDS:
            self.started.popleft()
        if len(self.started) >= STARTS:
            raise Problem("drawing processes are asked for too often")
        self.started.append(now)
        apps_end, childs_end = socket.socketpair()
        read, write = os.pipe()
        os.set_blocking(read, False)
        try:
            running = box.start(
                self.description,
                [*box.RUNTIME, *RUN, str(childs_end.fileno())],
                change=self.change,
                keep=[childs_end.fileno()],
                stdout=write,
                stderr=write,
            )
        except BaseException:
            os.close(read)
            apps_end.close()
            raise
        finally:
            os.close(write)
            childs_end.close()
        running.log.setblocking(False)
        child = _Child(running, read, os.pidfd_open(running.process.pid))
        when = GLib.IOCondition.IN | GLib.IOCondition.HUP
        for fd, then, priority in (
            (read, self._printed, GLib.PRIORITY_DEFAULT_IDLE),
            (running.log.fileno(), self._logged, GLib.PRIORITY_DEFAULT_IDLE),
            (child.pidfd, self._exited, GLib.PRIORITY_DEFAULT),
        ):
            child.watches.append(GLib.unix_fd_add_full(priority, fd, when, then, child))
        self.running.append(child)
        return apps_end

    def _printed(self, fd: int, _: object, child: _Child) -> bool:
        try:
            piece = os.read(fd, 65536)
        except BlockingIOError:
            return True
        if piece:
            self.said(piece)
        return bool(piece)

    def _logged(self, _: int, __: object, child: _Child) -> bool:
        with contextlib.suppress(OSError):
            self.logged(child.running.log.recv(65536))
        return True

    def _exited(self, _: int, __: object, child: _Child) -> bool:
        self._end(child)
        return False

    def _end(self, child: _Child) -> None:
        self.running.remove(child)
        for watch in child.watches:
            if GLib.main_context_default().find_source_by_id(watch):
                GLib.source_remove(watch)
        child.running.process.kill()
        child.running.process.wait()
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            while piece := os.read(child.output, 65536):
                self.said(piece)
        child.running.close()
        os.close(child.output)
        os.close(child.pidfd)

    def close(self) -> None:
        for child in list(self.running):
            self._end(child)
