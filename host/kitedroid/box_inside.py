"""Prepares a box from within, before the app is in it: box_inside.py LOG FD MEMORY PROCESSES.

A program of its own, because a process can enter another user space only while it has a single thread, and
never comes back. It reads bubblewrap's `--info-fd` on its input, sets the limits, and makes the socket for
log messages at LOG within the box's network space: how many messages may wait there is decided by the space
that the socket is made in (T6). The socket goes out through FD, a Unix socket; on a failure, words go.
"""

import ctypes
import fcntl
import json
import os
import resource
import socket
import sys

# linux/nsfs.h: the user space that another space belongs to.
OWNER_OF_SPACE = 0xB701
# As systemd sets it for the desktop, and Android for itself 600.
WAITING_MESSAGES = b"512"
RECEIVE_BUFFER = 4 * 1024 * 1024


def child() -> int:
    """The box's first process, as bubblewrap tells it."""
    told = b""
    # Not until the pipe ends: a program that watches bubblewrap, such as strace, holds it open too.
    while not told.rstrip().endswith(b"}"):
        more = os.read(0, 4096)
        if not more:
            raise OSError("bubblewrap ended")
        told += more
    return json.loads(told)["child-pid"]


def limit(pid: int, memory: int, processes: int) -> None:
    # A picture of the app's memory on the disk would hold its secrets.
    resource.prlimit(pid, resource.RLIMIT_CORE, (0, 0))
    if memory:
        resource.prlimit(pid, resource.RLIMIT_DATA, (memory, memory))
    if processes:
        resource.prlimit(pid, resource.RLIMIT_NPROC, (processes, processes))


def enter(space: int) -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.setns(space, 0):
        number = ctypes.get_errno()
        raise OSError(number, f"entering the box's spaces: {os.strerror(number)}")


def listen(pid: int, path: str) -> socket.socket:
    network = os.open(f"/proc/{pid}/ns/net", os.O_RDONLY)
    enter(fcntl.ioctl(network, OWNER_OF_SPACE))
    enter(network)
    with open("/proc/sys/net/unix/max_dgram_qlen", "wb") as setting:
        setting.write(WAITING_MESSAGES)
    log = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    log.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, RECEIVE_BUFFER)
    log.bind(path)
    return log


def main() -> None:
    path, fd, memory, processes = sys.argv[1], *map(int, sys.argv[2:])
    with socket.socket(fileno=fd) as out:
        try:
            pid = child()
            limit(pid, memory, processes)
            log = listen(pid, path)
        except (FileNotFoundError, ProcessLookupError) as error:
            out.sendall(f"bubblewrap ended before the box was ready ({error})".encode()[:900])
            sys.exit(1)
        except (OSError, ValueError) as error:
            out.sendall(str(error).encode()[:900])
            sys.exit(1)
        socket.send_fds(out, [b"ready"], [log.fileno()])


if __name__ == "__main__":
    main()
