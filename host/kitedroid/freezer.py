"""Stops a box so that nothing in it runs, and lets it go on. With a scope of systemd's, the cgroup's own
freezer does it, for all in it at once. Without, signals do: to the processes of the box's process space and
to no other, each held by a descriptor, so that a number used again is never signalled."""

import contextlib
import os
import signal
import sys
from pathlib import Path

CGROUPS = Path("/sys/fs/cgroup")
# A stopped process starts no other, so the next look finds nothing new; more than this is a fault.
LOOKS_AT_MOST = 5


def cgroup_of(pid: int, unit: str, root: Path = CGROUPS, proc: Path = Path("/proc")) -> Path | None:
    """The cgroup of `pid`, only if it is the scope named `unit`: never another's, least of all our own."""
    if not unit:
        return None
    try:
        lines = (proc / str(pid) / "cgroup").read_text().splitlines()
    except OSError:
        return None
    for line in lines:
        if line.startswith("0::/") and line.rsplit("/", 1)[1] == f"{unit}.scope":
            found = root / line[4:]
            return found if (found / "cgroup.freeze").is_file() else None
    return None


def process_space(pid: int, proc: Path = Path("/proc")) -> int:
    """The number of the process space `pid` is in, or 0 where that cannot be told or it is our own."""
    try:
        found = os.stat(proc / str(pid) / "ns/pid").st_ino
        ours = os.stat(proc / "self/ns/pid").st_ino
    except OSError:
        return 0
    return 0 if found == ours else found


class Freezer:
    def __init__(self, first: int, unit: str, space: int) -> None:
        """`first` is a process of the box, `unit` its scope's name ("" without one) and `space` its process
        space's number, taken when the box was new."""
        self.first, self.unit, self.space = first, unit, space
        self.group: Path | None = None
        self.held: dict[int, int] = {}
        self.frozen = False

    def freeze(self) -> None:
        if self.frozen:
            return
        self.frozen = True
        self.group = cgroup_of(self.first, self.unit)
        if self.group:
            try:
                (self.group / "cgroup.freeze").write_text("1")
                return
            except OSError as error:
                print(f"kite-droidd: the scope cannot be frozen, signals do: {error}", file=sys.stderr)
                self.group = None
        self._stop_all()

    def _stop_all(self) -> None:
        if not self.space:
            return
        for _ in range(LOOKS_AT_MOST):
            new = False
            for name in os.listdir("/proc"):
                if name.isdigit() and int(name) not in self.held and self._stop(int(name)):
                    new = True
            if not new:
                return

    def _stop(self, pid: int) -> bool:
        try:
            held = os.pidfd_open(pid)
        except OSError:
            return False
        # Looked at after it is held: if the number has gone to another since, the signal reaches nobody.
        try:
            if os.stat(f"/proc/{pid}/ns/pid").st_ino == self.space:
                signal.pidfd_send_signal(held, signal.SIGSTOP)
                self.held[pid] = held
                return True
        except OSError:
            pass
        os.close(held)
        return False

    def thaw(self) -> None:
        """Safe to call at any time; also after the box has ended."""
        self.frozen = False
        if self.group:
            with contextlib.suppress(OSError):
                (self.group / "cgroup.freeze").write_text("0")
            self.group = None
        for held in self.held.values():
            with contextlib.suppress(OSError):
                signal.pidfd_send_signal(held, signal.SIGCONT)
            os.close(held)
        self.held.clear()
