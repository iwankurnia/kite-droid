"""An app's log on disk: what Android logged and what its box printed. It may hold anything the app knows, so
it is this person's to read only, stays on the computer, and is never more than two files of 1 MB."""

import os
from pathlib import Path

from .paths import check_app_id

LARGEST = 1024 * 1024
# What waits in memory before it is written, so that not every line costs a write.
BUFFERED = 32 * 1024


def _files(folder: Path, app: str) -> tuple[Path, Path]:
    """The older one, then the one that is written."""
    name = f"{check_app_id(app)}.log"
    return folder / f"{name}.1", folder / name


class Log:
    def __init__(self, folder: Path, app: str) -> None:
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        folder.chmod(0o700)
        self.older, self.path = _files(folder, app)
        self.waiting = bytearray()
        self.fd = -1
        self.size = 0
        self._open()

    def _open(self) -> None:
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
        self.fd = os.open(self.path, flags, 0o600)
        os.fchmod(self.fd, 0o600)
        self.size = os.fstat(self.fd).st_size

    def write(self, data: bytes) -> None:
        self.waiting += data
        if len(self.waiting) >= BUFFERED:
            self.flush()

    def flush(self) -> None:
        """A disk that is full loses the lines, and nothing else."""
        data, self.waiting = memoryview(bytes(self.waiting)), bytearray()
        try:
            while data and self.fd >= 0:
                if self.size >= LARGEST:
                    os.close(self.fd)
                    self.fd = -1
                    os.replace(self.path, self.older)
                    self._open()
                done = os.write(self.fd, data[: LARGEST - self.size])
                self.size += done
                data = data[done:]
        except OSError:
            pass

    def close(self) -> None:
        """Safe to call twice."""
        self.flush()
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1


def read(folder: Path, app: str) -> str:
    found = b""
    for path in _files(folder, app):
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError:
            continue
        with open(fd, "rb") as file:
            found += file.read(2 * LARGEST)
    return found.decode(errors="replace")


def remove(folder: Path, app: str) -> None:
    for path in _files(folder, app):
        path.unlink(missing_ok=True)
