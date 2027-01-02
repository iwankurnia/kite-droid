"""Prepares a box from within, before the app is in it: box_inside.py LOG FD MEMORY PROCESSES [RULES].

A program of its own, because a process can enter another user space only while it has a single thread, and
never comes back. It reads bubblewrap's `--info-fd` on its input, sets the limits, and makes the socket for
log messages at LOG within the box's network space: how many messages may wait there is decided by the space
that the socket is made in (T6). The socket goes out through FD, a Unix socket, with the box's first
process's number; on a failure, words go. For a box with a network it sets the rules of network.py
in there first; `box_inside.py --rules PID`, with the rules on its input, sets them anew later.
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
# Open files of each process in a box. Files that are on their way through sockets count for the person, not
# for the box, and a program is refused to send one when there are more than its own limit: 1024 for most of a
# desktop. With this limit an app gets to 759 (measured), and the desktop goes on. Real apps have about 110.
OPEN_FILES = 640
NFTABLES = "libnftables.so.1"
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
    resource.prlimit(pid, resource.RLIMIT_NOFILE, (OPEN_FILES, OPEN_FILES))
    if memory:
        resource.prlimit(pid, resource.RLIMIT_DATA, (memory, memory))
    if processes:
        resource.prlimit(pid, resource.RLIMIT_NPROC, (processes, processes))


def enter(space: int) -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.setns(space, 0):
        number = ctypes.get_errno()
        raise OSError(number, f"entering the box's spaces: {os.strerror(number)}")


def join(pid: int) -> None:
    """Into the box's network space, with all rights there."""
    network = os.open(f"/proc/{pid}/ns/net", os.O_RDONLY)
    enter(fcntl.ioctl(network, OWNER_OF_SPACE))
    enter(network)


def restrict(rules: str) -> None:
    """By nftables' own library, in this process: a program that it started would have lost the rights that
    entering the box's spaces gave."""
    try:
        library = ctypes.CDLL(NFTABLES)
    except OSError as error:
        raise OSError(f"{NFTABLES} is missing: install the package `nftables` ({error})") from None
    library.nft_ctx_new.restype = ctypes.c_void_p
    library.nft_ctx_get_error_buffer.restype = ctypes.c_char_p
    context = ctypes.c_void_p(library.nft_ctx_new(0))
    library.nft_ctx_buffer_error(context)
    if library.nft_run_cmd_from_buffer(context, rules.encode()):
        why = library.nft_ctx_get_error_buffer(context).decode(errors="replace")
        raise OSError(f"the network's rules could not be set: {why[:400]}")
    library.nft_ctx_free(context)


def listen(pid: int, path: str) -> socket.socket:
    join(pid)
    with open("/proc/sys/net/unix/max_dgram_qlen", "wb") as setting:
        setting.write(WAITING_MESSAGES)
    log = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    log.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, RECEIVE_BUFFER)
    log.bind(path)
    return log


def main() -> None:
    if sys.argv[1] == "--rules":
        join(int(sys.argv[2]))
        restrict(sys.stdin.read())
        return
    path, fd, memory, processes = sys.argv[1], *map(int, sys.argv[2:5])
    with socket.socket(fileno=fd) as out:
        try:
            pid = child()
            limit(pid, memory, processes)
            log = listen(pid, path)
            if len(sys.argv) > 5:
                restrict(sys.argv[5])
        except (FileNotFoundError, ProcessLookupError) as error:
            out.sendall(f"bubblewrap ended before the box was ready ({error})".encode()[:900])
            sys.exit(1)
        except (OSError, ValueError) as error:
            out.sendall(str(error).encode()[:900])
            sys.exit(1)
        socket.send_fds(out, [f"ready {pid}".encode()], [log.fileno()])


if __name__ == "__main__":
    main()
