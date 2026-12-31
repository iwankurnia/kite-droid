"""An app that is none: it speaks the protocol's window part, shows a board of single pixels in plain
memory, follows every new size, and prints each line it hears.

    made_up_app.py SOCKET [MODE]

MODE is something an app may do at an awkward moment, instead of following sizes:
    unbuffer    gives a buffer up while its picture still waits for the fence, then lets the fence pass
    overtaken   does the same, but shows another picture before the fence passes
    twice       shows one picture, a second once that was painted, and then nothing more
    refused     shows a buffer that no desktop takes, behind a fence that has passed
"""

import array
import fcntl
import json
import os
import socket
import sys

AB24 = int.from_bytes(b"AB24", "little")
F_ADD_SEALS, F_SEAL_SHRINK = 1033, 2  # linux/fcntl.h
BLACK, WHITE = b"\0\0\0\xff", b"\xff\xff\xff\xff"


def board(width: int, height: int) -> int:
    """A sealed memfd with black and white pixels by turns, so that any blur shows."""
    rows = [(b"".join((BLACK, WHITE)) * width)[at : at + 4 * width] for at in (0, 4)]
    handle = os.memfd_create("board", os.MFD_ALLOW_SEALING)
    with os.fdopen(os.dup(handle), "wb") as file:
        for row in range(height):
            file.write(rows[row % 2])
    fcntl.fcntl(handle, F_ADD_SEALS, F_SEAL_SHRINK)
    return handle


class App:
    def __init__(self, path: str, mode: str = ""):
        self.mode = mode
        self.link = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.link.connect(path)
        self.buf = self.seq = 0

    def say(self, message: dict, files: tuple[int, ...] = ()) -> None:
        rights = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", files))] if files else []
        data = json.dumps(message).encode() + b"\n"
        sent = self.link.sendmsg([data], rights)
        self.link.sendall(data[sent:])

    def show(self, width: int, height: int, fences: tuple[int, ...] = ()) -> None:
        self.buf += 1
        self.seq += 1
        handle = board(width, height)
        about = {"ev": "shm", "layer": 1, "buf": self.buf, "w": width, "h": height, "fourcc": AB24}
        self.say({**about, "stride": 4 * width}, (handle,))
        os.close(handle)
        placed = {"layer": 1, "buf": self.buf, "x": 0, "y": 0, "w": width, "h": height, "dim": 0}
        self.present(placed, fences)

    def present(self, placed: dict, fences: tuple[int, ...]) -> None:
        about = {"ev": "present", "layers": [placed], "seq": self.seq}
        self.say({**about, "fences": len(fences)}, fences)

    def unbuffer(self, buf: int) -> None:
        self.say({"ev": "unbuffer", "layer": 1, "buf": buf})

    def awkwardly(self, mode: str, width: int, height: int) -> None:
        """A pipe stands for the fence: it has passed once there is something to read."""
        passed, fence = os.pipe()
        if mode == "refused":
            # Shared memory passes for a graphics buffer until the desktop asks the chip about it.
            handle = board(width, height)
            plane = {"offset": 0, "stride": 4 * width}
            about = {"ev": "buffer", "layer": 1, "buf": 1, "w": width, "h": height, "fourcc": AB24}
            # A layout of pixels that no chip has.
            self.say({**about, "modifier": 1 << 60, "planes": [plane]}, (handle,))
            os.close(handle)
            os.write(fence, b".")
            self.seq += 1
            placed = {"layer": 1, "buf": 1, "x": 0, "y": 0, "w": width, "h": height, "dim": 0}
            self.present(placed, (passed,))
            return
        self.show(width, height, (passed,))
        self.unbuffer(self.buf)
        if mode == "overtaken":
            self.show(width, height)
        os.write(fence, b".")

    def run(self) -> None:
        self.say({"id": 1, "do": "hello", "version": 1})
        size = None
        with self.link.makefile("rb") as lines:
            for line in lines:
                print(line.decode().rstrip(), flush=True)
                heard = json.loads(line)
                if heard.get("id") == 1:
                    size = heard["size"]
                    if self.mode == "twice":
                        self.show(1280, 800)
                    elif self.mode:
                        # As large as the screen: the window may still grow, and these modes do not follow.
                        self.awkwardly(self.mode, 1280, 800)
                    else:
                        self.show(*size)
                elif self.mode == "twice" and heard.get("ev") == "frame" and self.seq == 1:
                    self.show(1280, 800)
                elif self.mode:
                    continue
                elif heard.get("ev") == "released":
                    self.unbuffer(heard["buf"])
                elif heard.get("ev") == "configure" and [heard["w"], heard["h"]] != size:
                    size = [heard["w"], heard["h"]]
                    self.show(*size)
        print("closed", flush=True)


App(*sys.argv[1:]).run()
