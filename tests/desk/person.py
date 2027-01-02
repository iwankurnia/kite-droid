"""A person at the hidden desktop: looks, reads, presses and types. Every act waits until the picture has
stopped changing first, because a test is quicker than a window (T39)."""

import subprocess
import time
from dataclasses import dataclass

from desk import SCREEN, Desk

# The reading picture is this many times the screen's size: small letters are read badly.
SHARPNESS = 2


@dataclass(frozen=True)
class Picture:
    width: int
    height: int
    pixels: bytes  # red, green, blue, row by row


class Person:
    def __init__(self, desk: Desk):
        self.desk = desk

    def picture(self, scale: int = 1) -> Picture:
        command = ["grim", "-t", "ppm", "-o", SCREEN, "-s", str(scale), "-"]
        # A PPM file: "P6", width and height, the largest value, then the pixels.
        _, size, _, pixels = self.desk.run(command).split(b"\n", 3)
        width, height = map(int, size.split())
        return Picture(width, height, pixels)

    def wait_still(self, timeout: float = 10) -> Picture:
        """Two equal pictures 200 ms apart."""
        deadline = time.monotonic() + timeout
        last = self.picture()
        while True:
            time.sleep(0.2)
            now = self.picture()
            if now == last:
                return now
            if time.monotonic() > deadline:
                raise TimeoutError(f"the screen was still changing after {timeout} s")
            last = now

    def read(self) -> list[list[tuple[str, int, int]]]:
        """The lines of text on the screen; of each word, its text and the place of its middle."""
        self.wait_still()
        seen = self.picture(SHARPNESS)
        data = b"P6\n%d %d\n255\n" % (seen.width, seen.height) + seen.pixels
        command = ["tesseract", "stdin", "stdout", "--psm", "11", "tsv"]
        done = subprocess.run(command, input=data, capture_output=True, check=True, timeout=30)
        lines: dict[tuple, list[tuple[str, int, int]]] = {}
        for row in done.stdout.decode().splitlines()[1:]:
            fields = row.split("\t")
            # The columns: level, page, block, paragraph, line, word, left, top, width, height, sureness,
            # text. Level 5 is a word.
            if len(fields) == 12 and fields[0] == "5" and fields[11].strip():
                left, top, width, height = map(int, fields[6:10])
                middle = ((left + width // 2) // SHARPNESS, (top + height // 2) // SHARPNESS)
                lines.setdefault(tuple(fields[1:5]), []).append((fields[11].strip(), *middle))
        return list(lines.values())

    def find_text(self, text: str, timeout: float = 10) -> tuple[int, int]:
        """The place of the middle of this text, waited for until it shows. Case does not matter."""
        wanted = text.casefold().split()
        deadline = time.monotonic() + timeout
        while True:
            lines = self.read()
            for line in lines:
                words = [word.casefold() for word, _, _ in line]
                for start in range(len(words) - len(wanted) + 1):
                    if words[start : start + len(wanted)] == wanted:
                        found = line[start : start + len(wanted)]
                        return (found[0][1] + found[-1][1]) // 2, (found[0][2] + found[-1][2]) // 2
            if time.monotonic() > deadline:
                shown = [" ".join(word for word, _, _ in line) for line in lines]
                raise LookupError(f"'{text}' is not on the screen after {timeout} s; read: {shown}")

    def press(self, x: int | str, y: int | None = None, still: bool = True) -> None:
        """At a place, or on a text: press(100, 200) or press("Allow"). `still`: once nothing moves."""
        if isinstance(x, str):
            x, y = self.find_text(x)
        elif still:
            self.wait_still()
        self._move(x, y)
        self.desk.pointer.button(True)
        self.desk.pointer.button(False)

    def drag(self, x: int, y: int, to_x: int, to_y: int, steps: int = 20, still: bool = True) -> None:
        if still:
            self.wait_still()
        self._move(x, y)
        self.desk.pointer.button(True)
        for step in range(1, steps + 1):
            # A hand takes time: programs tell a drag from a jump by the movements in between.
            time.sleep(0.01)
            self._move(x + (to_x - x) * step // steps, y + (to_y - y) * step // steps)
        self.desk.pointer.button(False)

    def type(self, text: str) -> None:
        self.wait_still()
        self.desk.run(["wtype", "--", text])

    def key(self, name: str, still: bool = True) -> None:
        """A key by its name in XKB, such as BackSpace or Return. `still`: once nothing moves."""
        if still:
            self.wait_still()
        self.desk.run(["wtype", "-k", name])

    def _move(self, x: int, y: int) -> None:
        # In the screen's own units, which are not its pixels once it is scaled.
        screen = self.picture()
        self.desk.pointer.move(x, y, screen.width, screen.height)
