"""The pictures that the made-up camera films: eight bars of known colours, with a code to read below them
if there is one. Each is a list of bands, from the top: a height, and what stands beside each other there as
widths and colours. All widths and heights are even, as two pixels share a colour in most formats."""

import subprocess
from pathlib import Path

WHITE, YELLOW, CYAN, GREEN = (235, 235, 235), (200, 200, 20), (20, 200, 200), (20, 180, 20)
MAGENTA, RED, BLUE, BLACK = (200, 20, 200), (200, 20, 20), (20, 20, 200), (16, 16, 16)
BARS = (WHITE, YELLOW, CYAN, GREEN, MAGENTA, RED, BLUE, BLACK)
CAMERA = Path(__file__).resolve().parents[2] / "build/bridge/test/camera"

Colour = tuple[int, int, int]
Scene = list[tuple[int, list[tuple[int, Colour]]]]


def bars(width: int, height: int) -> Scene:
    each = width // 16 * 2
    return [(height, [(each, colour) for colour in BARS[:-1]] + [(width - 7 * each, BLACK)])]


def code(width: int, height: int, rows: list[str]) -> Scene:
    """A square of dark and light fields ("#" and anything else) on white, as large as fits."""
    side = len(rows) + 8
    field = min(width, height) // side // 2 * 2
    left, top = (width - field * len(rows)) // 4 * 2, (height - field * len(rows)) // 4 * 2
    right = width - left - field * len(rows)
    lines = [
        (field, [(left, WHITE), *((field, BLACK if one == "#" else WHITE) for one in row), (right, WHITE)])
        for row in rows
    ]
    return [(top, [(width, WHITE)]), *lines, (height - top - field * len(rows), [(width, WHITE)])]


def yuv(colour: Colour) -> tuple[int, int, int]:
    """BT.601 at reduced range, as webcams give it."""
    r, g, b = colour
    y = 16 + 0.257 * r + 0.504 * g + 0.098 * b
    return (
        round(y),
        round(128 - 0.148 * r - 0.291 * g + 0.439 * b),
        round(128 + 0.439 * r - 0.368 * g - 0.071 * b),
    )


def nv12(scene: Scene) -> bytes:
    light, colours = [], []
    for height, runs in scene:
        light.append(b"".join(bytes([yuv(c)[0]]) * w for w, c in runs) * height)
        colours.append(b"".join(bytes(yuv(c)[1:]) * (w // 2) for w, c in runs) * (height // 2))
    return b"".join(light + colours)


def i420(scene: Scene) -> bytes:
    planes: list[list[bytes]] = [[], [], []]
    for height, runs in scene:
        for plane, less in ((0, 1), (1, 2), (2, 2)):
            row = b"".join(bytes([yuv(c)[plane]]) * (w // less) for w, c in runs)
            planes[plane].append(row * (height // less))
    return b"".join(b"".join(plane) for plane in planes)


def yuy2(scene: Scene) -> bytes:
    def pair(colour: Colour) -> bytes:
        y, u, v = yuv(colour)
        return bytes([y, u, y, v])

    return b"".join(b"".join(pair(c) * (w // 2) for w, c in runs) * height for height, runs in scene)


def bgrx(scene: Scene) -> bytes:
    return b"".join(b"".join(bytes([*c[::-1], 255]) * w for w, c in runs) * height for height, runs in scene)


def mjpg(scene: Scene) -> bytes:
    """A JPEG of it, as webcams send at large sizes."""
    import gi

    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf, GLib

    rgb = b"".join(b"".join(bytes(c) * w for w, c in runs) * height for height, runs in scene)
    height, width = sum(one for one, _ in scene), sum(w for w, _ in scene[0][1])
    whole = GdkPixbuf.Pixbuf.new_from_bytes(
        GLib.Bytes.new(rgb), GdkPixbuf.Colorspace.RGB, False, 8, width, height, width * 3
    )
    return whole.save_to_bufferv("jpeg", ["quality"], ["92"])[1]


MAKERS = {"nv12": nv12, "i420": i420, "yuy2": yuy2, "bgrx": bgrx, "mjpg": mjpg}


class MadeUpCamera:
    """A camera on the test's desktop. `ways` are format, width, height and rate; `draw` makes the scene."""

    def __init__(self, desk, ways, draw=bars, name: str = "made-up-camera") -> None:
        self.desk, self.name = desk, name
        words = []
        for kind, width, height, rate in ways:
            file = desk.folder / f"{name}-{kind}-{width}x{height}"
            file.write_bytes(MAKERS[kind](draw(width, height)))
            words.append(f"{kind}:{width}x{height}@{rate}:{file}")
        self.process: subprocess.Popen = desk.start([str(CAMERA), name, *words], name=name)

    def films(self) -> bool:
        said = [line for line in self.desk.log(self.name).split("\n") if line in ("on", "off")]
        return bool(said) and said[-1] == "on"

    def unplug(self) -> None:
        self.process.kill()
