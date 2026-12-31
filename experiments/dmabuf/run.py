#!/usr/bin/env python3
"""Runs the experiment of M2.1 in a container, on the hidden test desktop.

    experiments/dmabuf/run.py list
    experiments/dmabuf/run.py cost [NAME...]      # what each way costs at 1080p60
    experiments/dmabuf/run.py pixels [NAME...]    # is a buffer shown pixel for pixel at 100, 125, 150 %?
    experiments/dmabuf/run.py torn [NAME...]      # is a picture ever shown before it is finished?

Give the numbers of one computer only with nothing else running on it.
"""

import contextlib
import json
import os
import re
import shutil
import socket
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Self

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "experiments/dmabuf"
OUT = ROOT / "build/dmabuf"
IMAGE = "kite-droid-experiment-dmabuf"
SECONDS = 5  # one measurement
TIMES = 3  # measurements of each way, after a second to settle
SIZE = (1920, 1080)

# desktop: with the chip or without; env: what GTK is told; viewer and producer: their options.
WAYS = {
    "wayland": {},
    "wayland-still": {"producer": ["still=/tmp/still"]},
    "wayland-weak": {"viewer": ["--back", "weak"]},
    "wayland-aligned": {"viewer": ["--show", "aligned"]},
    "wayland-offload": {"viewer": ["--show", "offload"]},
    "wayland-offload-aligned": {"viewer": ["--show", "offload-aligned"]},
    "wayland-vulkan": {"env": {"GSK_RENDERER": "vulkan"}},
    "wayland-linear": {"producer": ["linear=1"]},
    "wayland-cairo": {"env": {"GSK_RENDERER": "cairo"}},
    "x11": {"x11": True},
    "x11-vulkan": {"x11": True, "env": {"GSK_RENDERER": "vulkan"}},
    "memory": {"producer": ["kind=memory"]},
    "memory-x11": {"x11": True, "producer": ["kind=memory"]},
    "memory-nochip": {"nochip": True, "producer": ["kind=memory"]},
    # Red and blue change places here; the cost is what counts.
    "memory-nochip-bgrx": {
        "nochip": True,
        "producer": ["kind=memory"],
        "viewer": ["--format", "B8G8R8X8"],
    },
    "memory-nochip-bgra": {
        "nochip": True,
        "producer": ["kind=memory"],
        "viewer": ["--format", "B8G8R8A8_PREMULTIPLIED"],
    },
    "memory-nochip-gl": {"nochip": True, "env": {"GSK_RENDERER": "gl"}, "producer": ["kind=memory"]},
}


def outside(words: list[str]) -> int:
    """Builds the image and runs this file again in a container of it."""
    engine = "podman" if shutil.which("podman") else "docker"
    listed = [engine, "images", "--format", "{{.Repository}}:{{.Tag}}"]
    images = subprocess.run(listed, capture_output=True, text=True, check=True).stdout.split()
    desk = next((name for name in images if "kite-droid-desk:" in name), None)
    if not desk:
        print("run.py: there is no image of the test desktop: tools/kd test desk", file=sys.stderr)
        return 1
    # Named after the desktop it stands on, and so made only once.
    image = f"{IMAGE}:{desk.rpartition(':')[2]}"
    build = ["build", "--quiet", "--tag", image, "--build-arg", f"DESK={desk}"]
    build += ["--file", str(HERE / "Dockerfile"), str(HERE)]
    if not any(name.endswith(image) for name in images):
        subprocess.run([engine, *build], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    OUT.mkdir(parents=True, exist_ok=True)
    line = [engine, "run", "--rm", "--network", "none", "--user", "0:0", "--device", "/dev/dri/renderD128"]
    line += ["--cap-drop", "ALL", "--volume", f"{ROOT}:/src:ro", "--volume", f"{OUT}:/src/build/dmabuf"]
    line += ["--env", "HOME=/tmp", "--env", "PYTHONDONTWRITEBYTECODE=1", "--workdir", "/src", image]
    return subprocess.run([*line, "python3", "experiments/dmabuf/run.py", *words], check=False).returncode


def chip_seconds(pid: int) -> float:
    """How long the chip has worked for this process, from the kernel's own count."""
    clients = {}
    for info in Path(f"/proc/{pid}/fdinfo").iterdir():
        with contextlib.suppress(OSError):
            text = info.read_text()
            if client := re.search(r"drm-client-id:\s*(\d+)", text):
                clients[client[1]] = sum(int(n) for n in re.findall(r"drm-engine-\w+:\s*(\d+) ns", text))
    return sum(clients.values()) / 1e9


def used(pid: int) -> tuple[float, float]:
    from measure import processor_ticks

    return processor_ticks(pid) / os.sysconf("SC_CLK_TCK"), chip_seconds(pid)


class Scene:
    """The desktop with one viewer and one producer on it."""

    def __init__(self, way: dict, producer: tuple = (), viewer: tuple = (), scale: float = 1):
        from desk import Desk

        self.way, self.scale = way, scale
        self.more, self.viewer_more = producer, viewer
        self.desk = Desk(gpu=not way.get("nochip"), size=SIZE)

    def __enter__(self) -> Self:
        from desk import wait_for

        desk = self.desk.__enter__()
        environment = desk.programs.environment
        # The pointer would be in the pictures of the screen.
        desk.run(["swaymsg", "seat", "*", "hide_cursor", "100"])
        if self.scale != 1:
            desk.run(["swaymsg", "output", "*", "scale", str(self.scale)])
        if self.way.get("x11"):
            told = desk.folder / "display"
            desk.run(["swaymsg", "exec", f'printf "%s." "$DISPLAY" > {told}'])
            wait_for(lambda: told.exists() and told.read_text().endswith("."), "the X11 display's name")
            environment |= {"GDK_BACKEND": "x11", "DISPLAY": told.read_text()[:-1]}
        environment |= self.way.get("env", {})
        ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        with ours, theirs:
            for end in (ours, theirs):
                end.setblocking(True)
            view = ["python3", "/src/experiments/dmabuf/viewer.py", str(ours.fileno())]
            view += [*self.way.get("viewer", []), *self.viewer_more]
            pipes = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE, "text": True}
            self.viewer = desk.start(view, "viewer", pass_fds=[ours.fileno()], **pipes)
            draw = ["/tmp/producer", str(theirs.fileno()), "kind=chip"]
            draw += [*self.way.get("producer", []), *self.more]
            self.producer = desk.start(draw, "producer", pass_fds=[theirs.fileno()], stdout=subprocess.PIPE)
        return self

    def __exit__(self, *error: object) -> None:
        self.desk.close()

    def ask(self) -> dict:
        if self.producer.poll():
            raise SystemExit(f"the producer ended:\n{self.desk.log('producer')}")
        self.viewer.stdin.write("\n")
        self.viewer.stdin.flush()
        if not (line := self.viewer.stdout.readline()):
            raise SystemExit(f"the viewer ended:\n{self.desk.log('viewer')}")
        return json.loads(line)

    def wait_for_picture(self) -> None:
        """A window with a title bar takes a second or more to come: the picture tells, not the clock."""
        from desk import wait_for

        wait_for(lambda: self.ask()["shown"], "the first picture")
        time.sleep(0.5)

    def screen(self) -> tuple[int, int, bytes]:
        """The desktop's screen: width, height and RGB rows, in real pixels."""
        data = self.desk.run(["grim", "-t", "ppm", "-"])
        _, size, _, pixels = data.split(b"\n", 3)
        width, height = map(int, size.split())
        return width, height, pixels

    def others(self) -> dict[str, int]:
        pids = {"viewer": self.viewer.pid, "producer": self.producer.pid, "sway": self.desk.pid_of("sway")}
        for folder in Path("/proc").iterdir():
            with contextlib.suppress(OSError):
                if (
                    self.way.get("x11")
                    and folder.name.isdigit()
                    and (folder / "comm").read_text().strip() == "Xwayland"
                ):
                    pids["xwayland"] = int(folder.name)
        return pids


def spread(values: list[float], digits: int = 1) -> str:
    low, middle, high = min(values), statistics.median(values), max(values)
    return f"{middle:.{digits}f} ({low:.{digits}f}-{high:.{digits}f})"


def cost(name: str) -> None:
    from measure import memory

    with Scene(WAYS[name], (f"seconds={SECONDS * TIMES + 6}",)) as scene:
        scene.wait_for_picture()
        time.sleep(1)
        first = scene.ask()
        pids = scene.others()
        earlier = {w: memory(Path(f"/proc/{p}/smaps").read_text())[0]["own"] for w, p in pids.items()}
        processor = {who: [] for who in pids}
        chip = {who: [] for who in pids}
        seen = []
        for _ in range(TIMES):
            before, start = {who: used(pid) for who, pid in pids.items()}, time.monotonic()
            time.sleep(SECONDS)
            after, elapsed = {who: used(pid) for who, pid in pids.items()}, time.monotonic() - start
            seen.append(scene.ask())
            for who in pids:
                processor[who].append(100 * (after[who][0] - before[who][0]) / elapsed)
                chip[who].append(100 * (after[who][1] - before[who][1]) / elapsed)
        sizes = {w: memory(Path(f"/proc/{p}/smaps").read_text())[0] for w, p in pids.items()}
        scene.viewer.stdin.close()
        ending = json.loads(scene.producer.communicate()[0])
        complaints = [
            line for line in scene.desk.log("viewer").splitlines() if line and "FINISHME" not in line
        ]
    middles, most = [s["delay_ms"][0] for s in seen], max(s["delay_ms"][1] for s in seen)
    lines = [
        f"\n{name}: {first['renderer']}, {first['size']}",
        f"layout {ending['modifier']}, {ending['planes']} plane(s)",
        f"a second {spread([s['per_second'] for s in seen], 2)}",
        f"never shown {sum(s['replaced'] for s in seen)}, presented {sum(s['presented'] for s in seen)}",
        f"of the whole run: no buffer free {ending['none_free']}, late {ending['late']}",
        f"gaps > 25 ms {sum(s['long_gaps'] for s in seen)}, longest {max(s['longest_gap_ms'] for s in seen)}",
        f"sent to painted ms: middle {middles}, most {most}",
    ]
    print("\n  ".join(lines))
    for who in pids:
        kept = sizes[who]
        print(f"  {who:9} processor {spread(processor[who])} %, chip {spread(chip[who])} %")
        print(f"{'':12}PSS {kept['pss']} own {kept['own']} MB, before {earlier[who]}")
    if any(s["wrong_thread"] for s in seen):
        print("  the callback came on another thread")
    for line in complaints[:12]:
        print(f"  said: {line[:200]}")


def pixels(name: str) -> None:
    """Compares the screen with the buffer, row by row."""
    still = Path("/tmp/still")
    # Without a title bar the picture fills the screen; with one it begins below, at a place GTK chooses.
    for scale in (1, 1.25, 1.5):
        for bar in ([], ["--title-bar"]):
            still.unlink(missing_ok=True)
            with Scene(WAYS[name], (f"still={still}", "width=0"), tuple(bar), scale) as scene:
                scene.wait_for_picture()
                told = scene.ask()
                width, height, screen = scene.screen()
            whole = still.read_bytes()
            across, down = told["size"]
            buffer = bytearray(len(whole) // 4 * 3)
            for colour in range(3):
                buffer[colour::3] = whole[colour::4]
            rows = [bytes(buffer[at : at + across * 3]) for at in range(0, len(buffer), across * 3)]
            # The picture is in the lower right corner of the screen.
            left, top = width - across, height - down
            shown = [screen[(y * width + left) * 3 : (y + 1) * width * 3] for y in range(max(top, 0), height)]
            exact = sum(one == other for one, other in zip(rows, shown, strict=False))
            title = " with a title bar" if bar else ""
            print(f"{name} at {round(scale * 100)} %{title}: {exact} of {down} rows exact", end="")
            print(f"; {across} x {down} at {left}, {top}; GTK's scale {told['scale']}")


def torn(name: str) -> None:
    """Looks at the screen while pictures are sent long before the chip has finished them."""
    way = WAYS.get(name, {"producer": ["kind=memory", "early=1"]})
    mixed, looks, numbers = 0, 0, set()
    with Scene(way, ("seconds=14", "bands=20", "heavy=60")) as scene:
        scene.wait_for_picture()
        time.sleep(1)
        chip = chip_seconds(scene.producer.pid), time.monotonic()
        while looks < 40:
            width, _, screen = scene.screen()
            # The first two bytes of each row's first pixel are the picture's number.
            seen = {screen[at : at + 2] for at in range(0, len(screen), width * 3)}
            mixed += len(seen) > 1
            numbers |= seen
            looks += 1
        busy = 100 * (chip_seconds(scene.producer.pid) - chip[0]) / (time.monotonic() - chip[1])
    print(f"{name}: {mixed} of {looks} looks show two pictures at once")
    print(f"  {len(numbers)} different pictures; the producer kept the chip busy {busy:.0f} % of the time")


def offload(name: str) -> None:
    """What GTK says about handing the buffer to the desktop itself, without drawing it."""
    WAYS[name]["env"] = {"GDK_DEBUG": "offload"}
    for scale, bar in ((1, ()), (1.25, ()), (1.25, ("--title-bar",))):
        with Scene(WAYS[name], ("width=0", "seconds=9"), bar, scale) as scene:
            scene.wait_for_picture()
            told = [re.sub(r"0x\w+|\[\w+\]", "#", line) for line in scene.desk.log("viewer").splitlines()]
        words = [line for line in told if "ffload" in line or "ttach" in line]
        print(f"{name} at {scale} {bar}: {len(words)} lines, the last: {words[-3:]}")


def scales(name: str) -> None:
    """Which scale GTK works with in ten fresh windows at 125 %, at first and once it shows pictures."""
    for bar in ((), ("--title-bar",)):
        seen = []
        for _ in range(10):
            with Scene(WAYS[name], ("seconds=3",), bar, 1.25) as scene:
                begun = scene.ask()["scale"]
                scene.wait_for_picture()
                seen.append((begun, scene.ask()["scale"]))
        print(f"{name}, 125 %, {'title bar' if bar else 'no title bar'}: {seen}")


def inside(words: list[str]) -> int:
    sys.path[:0] = [str(ROOT / "tests/desk"), str(ROOT / "tools")]
    compile_line = "gcc -std=c11 -O2 -Wall -Wextra -Werror -I/usr/include/libdrm"
    compile_line += f" -o /tmp/producer {HERE}/producer.c -lgbm -lEGL -lGLESv2"
    subprocess.run(compile_line.split(), check=True)
    print(f"compiled after {time.process_time():.1f} s", flush=True)
    what = {"cost": cost, "pixels": pixels, "torn": torn, "scales": scales, "offload": offload}[words[0]]
    for name in words[1:] or WAYS:
        what(name)
    return 0


if __name__ == "__main__":
    if sys.argv[1:] in ([], ["list"]):
        print(__doc__, "\n".join(WAYS), sep="\n")
    else:
        in_container = Path("/run/.containerenv").exists() or Path("/.dockerenv").exists()
        sys.exit((inside if in_container else outside)(sys.argv[1:]))
