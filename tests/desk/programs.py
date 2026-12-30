"""The programs of one desktop: each is started with the desktop's mark in its environment, and ending the
desktop ends all of them, whoever started whom."""

import contextlib
import ctypes
import os
import signal
import subprocess
import time
import uuid
from pathlib import Path

# In the environment of everything started on a desktop, so that none of it can be missed at the end.
MARK = "KD_DESK"
PR_SET_CHILD_SUBREAPER = 36  # linux/prctl.h


class DeskError(Exception):
    """The desktop could not be started or did not answer. The message holds what the program said."""


def processes() -> list[int]:
    return [int(name) for name in os.listdir("/proc") if name.isdigit()]


class Programs:
    def __init__(self, logs: Path, environment: dict[str, str]):
        """`environment` is all that the programs will see of one."""
        self.logs = logs
        self.environment = environment | {MARK: uuid.uuid4().hex}
        self.started: dict[int, subprocess.Popen] = {}
        self.named: dict[str, int] = {}
        # Orphans of these programs come to us, so that we can see them end.
        ctypes.CDLL(None).prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0)

    def start(self, command: list[str], name: str = "", **options) -> subprocess.Popen:
        """Starts a program. Its messages go to a file, which `log(name)` reads."""
        name = name or Path(command[0]).name
        with open(self.logs / name, "ab") as log:
            options.setdefault("stdout", log)
            process = subprocess.Popen(
                command, env=self.environment, stderr=log, start_new_session=True, **options
            )
        self.started[process.pid] = process
        self.named[name] = process.pid
        return process

    def run(self, command: list[str], timeout: float = 30) -> bytes:
        """Runs a program to its end and gives what it printed."""
        done = subprocess.run(
            command,
            env=self.environment,
            capture_output=True,
            timeout=timeout,
            check=False,
            start_new_session=True,  # `_left` tells ours from the test's own by the session
        )
        if done.returncode:
            raise DeskError(f"`{' '.join(command)}` failed:\n{done.stderr.decode(errors='replace')}")
        return done.stdout

    def log(self, name: str) -> str:
        path = self.logs / name
        return path.read_text(errors="replace") if path.exists() else ""

    def end(self) -> None:
        """Ends every one of them: asks first, then kills. What ends when asked does so in milliseconds."""
        for how, patience in ((signal.SIGTERM, 1), (signal.SIGKILL, 5)):
            for pid in self._left():
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, how)
            deadline = time.monotonic() + patience
            while self._left() and time.monotonic() < deadline:
                time.sleep(0.02)
        if left := self._left():
            raise DeskError(f"these processes of the desktop would not end: {left}")
        self.started.clear()

    def _marked(self) -> set[int]:
        """Every live process that carries the mark, whoever started it."""
        mark = f"{MARK}={self.environment[MARK]}".encode()
        found = set()
        for pid in processes():
            with contextlib.suppress(OSError):
                if mark in Path(f"/proc/{pid}/environ").read_bytes().split(b"\0"):
                    found.add(pid)
        return found

    def _left(self) -> list[int]:
        """Collects what has ended and gives what is still there."""
        running = {pid for pid, process in self.started.items() if process.poll() is None}
        # First who is alive, then who has ended: one that ends between the two looks is still in the first,
        # so the caller looks again.
        alive = running | self._marked()
        for pid in processes():
            with contextlib.suppress(OSError):
                # "pid (name) state parent group session ...", where the name may hold anything.
                text = Path(f"/proc/{pid}/stat").read_text()
                state, parent, _, session = text.rsplit(")", 1)[1].split()[:4]
                # An orphan of the desktop that has ended. All of the desktop's programs are in sessions
                # other than ours; a child of the test itself is in ours and stays for the test to collect.
                ours = int(parent) == os.getpid() and int(session) != os.getsid(0)
                if not ours or pid in self.started:
                    continue
                if state == "Z":
                    os.waitpid(pid, os.WNOHANG)
                else:
                    # Also one that is just ending: its mark can no longer be read.
                    alive.add(pid)
        return sorted(alive)
