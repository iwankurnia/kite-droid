"""The two clocks of the schedule, and timers by the kernel's `timerfd`: one on the clock that goes on while
the computer sleeps, and one that says when the person's clock was set. GLib's own timeouts stand still in
sleep. By ctypes, as `os.timerfd_create` came with Python 3.13."""

import ctypes
import os
import time
from collections.abc import Callable
from pathlib import Path

from gi.repository import GLib

REALTIME, BOOTTIME = 0, 7
ABSOLUTE, CANCEL_ON_SET = 1, 2
# So far ahead that it never fires by itself.
NEVER = 10 * 365 * 24 * 3600 * 1000


class _Timespec(ctypes.Structure):
    _fields_ = [("seconds", ctypes.c_long), ("nanoseconds", ctypes.c_long)]


class _Timerspec(ctypes.Structure):
    _fields_ = [("interval", _Timespec), ("value", _Timespec)]


_libc = ctypes.CDLL(None, use_errno=True)


def now() -> tuple[int, int]:
    """The person's clock, and time since the computer started with its sleep counted, in milliseconds."""
    return time.time_ns() // 1_000_000, time.clock_gettime_ns(time.CLOCK_BOOTTIME) // 1_000_000


def boot_id() -> str:
    return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()


class Timer:
    """Calls `fired` once at a moment on its clock; `set` again for another. A realtime one also calls it
    when the clock is set."""

    def __init__(self, clock: int, fired: Callable[[], None]) -> None:
        self.clock, self.fired = clock, fired
        # TFD_NONBLOCK and TFD_CLOEXEC have the values of the file flags.
        self.fd = _libc.timerfd_create(clock, os.O_NONBLOCK | os.O_CLOEXEC)
        if self.fd < 0:
            raise OSError(ctypes.get_errno(), "making a timer failed")
        self.watch = GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, self.fd, GLib.IOCondition.IN, self._read)

    def set(self, at: int | None) -> None:
        """None: not at all."""
        spec = _Timerspec()
        flags = ABSOLUTE | (CANCEL_ON_SET if self.clock == REALTIME else 0)
        if at is not None:
            # Zero would switch it off; one nanosecond after is a moment past, which fires at once.
            at = max(at, 0)
            spec.value = _Timespec(at // 1000, at % 1000 * 1_000_000 or 1)
        if _libc.timerfd_settime(self.fd, flags, ctypes.byref(spec), None):
            raise OSError(ctypes.get_errno(), "setting a timer failed")

    def watch_the_clock(self) -> None:
        self.set(now()[0] + NEVER)

    def _read(self, *_: object) -> bool:
        try:
            os.read(self.fd, 8)
        except BlockingIOError:
            return True
        except OSError:
            # ECANCELED: the clock was set.
            pass
        self.fired()
        return True

    def close(self) -> None:
        if self.fd >= 0:
            GLib.source_remove(self.watch)
            os.close(self.fd)
            self.fd = -1
