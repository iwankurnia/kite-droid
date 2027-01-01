#!/usr/bin/env python3
"""Runs a class of ours in an app's box, inside one of `tools/kd`'s containers, with the log listened to.

    boxed.py [options] ID CLASS [arguments]

It is for our tests, until `kite-droid run` starts installed apps (M3.4). The box is the real one
(host/kitedroid/box.py); what is in it comes from where `kd` shows Android's parts.
"""

import argparse
import contextlib
import importlib.util
import os
import re
import shutil
import signal
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "host"))

from kitedroid import box

RENDER_NODE = Path("/dev/dri/renderD128")
HOST = Path("/host")
# A refused call in strace's words: `12 ptrace(0x10, ...) = -1 EPERM (Operation not permitted)`.
REFUSED_CALL = re.compile(r"^\d+ +(\w+)\(.*= -1 (EPERM|ENOSYS|EAFNOSUPPORT) ")


def logd():
    """platform/logd.py, by its path (T49)."""
    spec = importlib.util.spec_from_file_location("kd_logd", ROOT / "platform/logd.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["kd_logd"] = module
    spec.loader.exec_module(module)
    return module


def in_the_container(app: str, data: Path, **more) -> box.Box:
    """The box's description from what the container shows. `more` replaces parts of it."""
    parts = {
        "system": Path("/system"),
        "apex": Path("/apex"),
        "prepared": Path(os.environ["KD_PREPARED"]),
        "jar": Path(os.environ["CLASSPATH"]),
        "libraries": Path(os.environ["KD_NATIVE"]),
        "package": {},
        "data": data,
    }
    if Path(box.WEB_VIEW).is_dir():
        parts["web"] = Path(box.WEB_VIEW)
    if HOST.is_dir():
        files = [path for path in HOST.rglob("*") if path.is_file()]
        parts["desktop"] = {str(path.relative_to(HOST)): path for path in files}
        if RENDER_NODE.exists():
            parts["chip"] = box.Chip.find(RENDER_NODE)
    return box.Box(app, **{**parts, **more})


def for_a_container(words: list[str]) -> list[str]:
    """Container engines refuse to name a computer, even one in a new space, and are not to be weakened for
    it. So this one word of the box is not tried here; tests/unit/test_box.py sees that it is said."""
    at = words.index("--hostname")
    return words[:at] + words[at + 2 :]


def refused(trace: Path) -> str:
    found = Counter(
        match.groups() for line in trace.open(errors="replace") if (match := REFUSED_CALL.match(line))
    )
    return "".join(f"{count:6} {name} {why}\n" for (name, why), count in found.most_common())


def options() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--level", default="W", choices=list("VDIWEF"), help="the least of the log shown")
    parser.add_argument("--file", type=Path, help="gets all of the log")
    parser.add_argument("--data", type=Path, help="the app's folder; without it, one that is removed again")
    parser.add_argument("--package", type=Path, help="shown to the app; `@app` in the arguments names it")
    parser.add_argument("--link", type=Path, help="the desktop side's socket for this app")
    parser.add_argument("--picture", type=Path, help="gets what the app writes to `@picture`")
    parser.add_argument("--set", action="append", default=[], metavar="NAME=VALUE", help="for the app")
    parser.add_argument(
        "--shared", action="append", default=[], metavar="FOLDER=PATH[:w]", help="a folder of the person's"
    )
    parser.add_argument("--refused", type=Path, help="gets the refused system calls (slow: strace)")
    parser.add_argument("--trace", type=Path, help="gets strace's whole report")
    parser.add_argument("app", metavar="ID")
    parser.add_argument("command", nargs=argparse.REMAINDER, metavar="CLASS")
    return parser


def run(given: argparse.Namespace, scratch: Path) -> int:
    more = {"link": given.link, "settings": dict(word.split("=", 1) for word in given.set)}
    shared = {}
    for word in given.shared:
        place, _, path = word.partition("=")
        shared[place] = (Path(path.removesuffix(":w")), path.endswith(":w"))
    if shared:
        more["shared"] = shared
        more["settings"]["KD_SHARED"] = ",".join(
            place + (":w" if write else "") for place, (_, write) in shared.items()
        )
    if given.package:
        more["package"] = {"base.apk": given.package}
    data = given.data or scratch / "data"
    description = in_the_container(given.app, data, **more)
    places = {
        "@app": f"{description.package_folder}/base.apk",
        "@picture": f"{box.DATA['user']}/{given.app}/picture.png",
    }
    trace = given.trace or scratch / "trace"
    tracing = ["strace", "-f", "-o", str(trace)] if given.refused or given.trace else []
    everything = given.file.open("w", encoding="utf-8", buffering=1) if given.file else None
    listening = logd()

    def write(entry) -> None:
        if everything:
            everything.write(entry.lines())
        if listening.at_least(entry.level, given.level):
            sys.stderr.write(entry.lines())
            sys.stderr.flush()

    command = [*box.RUNTIME, *(places.get(word, word) for word in given.command)]
    running = box.start(description, command, prefix=tracing, change=for_a_container)
    listener = listening.Listener(write, ready=running.log)
    # The box ends with this program, whatever ends it.
    signal.signal(signal.SIGTERM, lambda *_: running.process.kill())
    try:
        code = running.process.wait()
    finally:
        listener.close()
        running.close()
    if given.refused:
        given.refused.write_text(refused(trace))
    if given.picture and code == 0:
        # The app could have put a link there, or a pipe that nobody writes to.
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with (
            contextlib.suppress(OSError),
            open(os.open(data / "user" / "picture.png", flags), "rb") as picture,
            given.picture.open("wb") as kept,
        ):
            shutil.copyfileobj(picture, kept)
    return code if code >= 0 else 128 - code


def main() -> int:
    given = options().parse_args()
    with tempfile.TemporaryDirectory(prefix="boxed-") as scratch:
        return run(given, Path(scratch))


if __name__ == "__main__":
    sys.exit(main())
