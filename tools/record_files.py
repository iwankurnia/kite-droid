#!/usr/bin/env python3
"""Notes which of Android's files are opened while a command runs (step M9.1).

    tools/record_files.py OUT -- tools/kd test apps

Adds the name of every file of cache/android that any program opened, containers included, to OUT. inotify
needs no root and tells of an open through whatever mount it came by, as long as the file is reached through a
folder that is watched. It does not tell of a look alone (`stat`, `access`, reading a link).
"""

import ctypes
import os
import select
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PARTS = ("system", "apex", "product")
IN_OPEN, IN_Q_OVERFLOW, IN_ISDIR = 0x20, 0x4000, 0x40000000
EVENT = struct.Struct("iIII")


def watch(tree: Path) -> tuple[int, dict[int, str]]:
    libc = ctypes.CDLL(None, use_errno=True)
    queue = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    folders: dict[int, str] = {}
    for part in PARTS:
        for place, _, _ in os.walk(tree / part):
            number = libc.inotify_add_watch(queue, os.fsencode(place), IN_OPEN)
            if number < 0:
                raise OSError(ctypes.get_errno(), f"cannot watch {place}")
            folders[number] = os.path.relpath(place, tree)
    return queue, folders


def take(queue: int, folders: dict[int, str], seen: set[str]) -> None:
    while True:
        try:
            data = os.read(queue, 1 << 16)
        except BlockingIOError:
            return
        at = 0
        while at < len(data):
            number, mask, _, length = EVENT.unpack_from(data, at)
            name = data[at + EVENT.size : at + EVENT.size + length].rstrip(b"\0")
            at += EVENT.size + length
            if mask & IN_Q_OVERFLOW:
                raise SystemExit("record_files: events were lost, the list would not be whole")
            if name and not mask & IN_ISDIR:
                seen.add(f"{folders[number]}/{os.fsdecode(name)}")


def main(words: list[str]) -> int:
    out, command = Path(words[0]), words[words.index("--") + 1 :]
    queue, folders = watch(ROOT / "cache/android")
    seen: set[str] = set(out.read_text().splitlines()) if out.exists() else set()
    child = subprocess.Popen(command)
    ended = os.pidfd_open(child.pid)
    while True:
        ready, _, _ = select.select([queue, ended], [], [])
        take(queue, folders, seen)
        if ended in ready:
            break
    out.write_text("".join(f"{name}\n" for name in sorted(seen)))
    print(f"record_files: {len(seen)} files in {out}")
    return child.wait()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
