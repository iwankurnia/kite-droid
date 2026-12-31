"""`kite-droid`'s end of the helper's socket: one line asked, one answered. Where no helper listens, neither
of its own nor through systemd, one is started."""

import contextlib
import fcntl
import json
import os
import socket
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from .paths import Paths, Problem

SOCKET = "control.sock"
LINE_AT_MOST = 4096
TOKEN_AT_MOST = 500
READY = "kite-droidd: listening"
# Longer than the helper gives an app to show its first picture.
ANSWER_SECONDS = 90
HELPER = (sys.executable, "-m", "kitedroid.daemon")


def _connect(folder: Path) -> socket.socket | None:
    link = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        link.connect(str(folder / SOCKET))
    except (FileNotFoundError, ConnectionRefusedError):
        link.close()
        return None
    return link


def _start(where: Paths, command: Sequence[str]) -> None:
    """Starts a helper of its own and waits until it listens."""
    where.logs.mkdir(parents=True, exist_ok=True, mode=0o700)
    package = str(Path(__file__).resolve().parent.parent)
    known = os.environ.get("PYTHONPATH")
    environment = {**os.environ, "PYTHONPATH": f"{package}:{known}" if known else package}
    # The token is for one window, and goes with the request.
    for name in ("XDG_ACTIVATION_TOKEN", "DESKTOP_STARTUP_ID"):
        environment.pop(name, None)
    with open(where.logs / "helper.log", "wb") as log:
        os.fchmod(log.fileno(), 0o600)
        helper = subprocess.Popen(
            list(command),
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=log,
            start_new_session=True,
        )
    with helper.stdout:
        said = helper.stdout.readline()
    if said.strip().decode(errors="replace") != READY:
        helper.wait()
        raise Problem(f"The helper did not start. {where.logs / 'helper.log'} says why.")


def _exchange(link: socket.socket, request: dict) -> dict | None:
    """None where the helper ended without answering."""
    with link:
        link.settimeout(ANSWER_SECONDS)
        said = bytearray()
        try:
            link.sendall(json.dumps(request).encode() + b"\n")
            while b"\n" not in said and (piece := link.recv(LINE_AT_MOST)):
                said += piece
        except TimeoutError:
            raise Problem("The helper does not answer.") from None
        except OSError:
            return None
    with contextlib.suppress(ValueError):
        answer = json.loads(said)
        return answer if isinstance(answer, dict) else None
    return None


def ask(where: Paths, request: dict, start: bool = True, command: Sequence[str] = HELPER) -> dict | None:
    """The helper's answer. None where no helper runs and `start` is false. A request that fails raises."""
    folder = where.sockets
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Twice: a helper that was just ending takes the request and says nothing.
    for _ in range(2):
        # One at a time, so that two of us do not start two helpers.
        with open(folder / "start.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            link = _connect(folder)
            if link is None:
                if not start:
                    return None
                _start(where, command)
                link = _connect(folder)
        answer = link and _exchange(link, request)
        if answer:
            if not answer.get("ok"):
                raise Problem(str(answer.get("why")))
            return answer
    raise Problem(f"The helper ended without answering. {where.logs / 'helper.log'} says why.")
