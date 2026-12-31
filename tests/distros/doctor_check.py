#!/usr/bin/env python3
"""Runs `kite-droid doctor` in this system, takes things away one by one and checks that it says so.

It deletes files of the system it runs in: only for a container that is thrown away, which `kd test distros`
starts. `doctor_check.py refused` is for one that may make no user namespace.
"""

import ctypes
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

COMMAND = Path(__file__).resolve().parents[2] / "host/kite-droid"
MARK = Path("/run/.containerenv"), Path("/.dockerenv")


class Instruction(ctypes.Structure):
    _fields_ = [
        ("code", ctypes.c_ushort),
        ("jt", ctypes.c_ubyte),
        ("jf", ctypes.c_ubyte),
        ("k", ctypes.c_uint32),
    ]


class Program(ctypes.Structure):
    _fields_ = [("length", ctypes.c_ushort), ("instructions", ctypes.POINTER(Instruction))]


def refuse_namespaces() -> None:
    """A system-call filter on this process and all it starts: no new user namespace. Not an engine's option,
    which `docker` in front of Podman cannot pass on."""
    load, equal, bit, give = 0x20, 0x15, 0x45, 0x06
    allow, refused, unknown = 0x7FFF0000, 0x00050000 | 1, 0x00050000 | 38
    unshare, clone, clone3 = 272, 56, 435
    steps = [
        (load, 0, 0, 0),  # the call's number
        (equal, 5, 0, unshare),
        (equal, 5, 0, clone3),  # "not there", so that glibc uses clone, whose flags can be seen
        (equal, 0, 2, clone),
        (load, 0, 0, 16),  # clone's first argument
        (bit, 1, 0, 0x10000000),
        (give, 0, 0, allow),
        (give, 0, 0, refused),
        (give, 0, 0, unknown),
    ]
    instructions = (Instruction * len(steps))(*steps)
    libc = ctypes.CDLL(None, use_errno=True)
    no_new_privileges, set_seccomp, filtered = 38, 22, 2
    program = Program(len(steps), instructions)
    if libc.prctl(no_new_privileges, 1, 0, 0, 0) or libc.prctl(set_seccomp, filtered, ctypes.byref(program)):
        sys.exit(f"the filter was not taken: {os.strerror(ctypes.get_errno())}")


def doctor() -> tuple[int, dict[str, dict]]:
    # A session bus of its own each time: a portal that was once started would otherwise stay.
    command = ["dbus-run-session", "--", sys.executable, str(COMMAND), "--json", "doctor"]
    done = subprocess.run(command, capture_output=True, text=True, timeout=120, check=False)
    checks = json.loads(done.stdout.strip().splitlines()[-1])["checks"]
    return done.returncode, {check["name"]: check for check in checks}


def states() -> dict[str, str]:
    return {name: check["state"] for name, check in doctor()[1].items()}


def expect(what: str, name: str, state: str, words: str = "") -> None:
    check = doctor()[1][name]
    if check["state"] != state or words not in check["found"]:
        sys.exit(f"{what}: expected {name} {state} {words!r}, doctor says {check['state']}: {check['found']}")


def delete(pattern: str) -> None:
    found = [path for folder in ("/usr", "/lib") for path in Path(folder).rglob(pattern)]
    if not found:
        sys.exit(f"nothing here is called {pattern}: the check would prove nothing")
    for path in found:
        path.unlink(missing_ok=True)


def main(words: list[str]) -> None:
    if not any(mark.exists() for mark in MARK):
        sys.exit("This deletes files of the system: it runs in a throwaway container only.")
    os.environ["XDG_RUNTIME_DIR"] = tempfile.mkdtemp()
    if words == ["refused"]:
        refuse_namespaces()
        expect("namespaces refused", "User namespaces", "missing", "refused")
        print("doctor told the truth")
        return
    server = socket.socket(socket.AF_UNIX)
    server.bind(os.path.join(os.environ["XDG_RUNTIME_DIR"], "pipewire-0"))
    server.listen(16)

    code, before = doctor()
    wanted = ("Kernel", "FSGSBASE", "User namespaces", "bubblewrap", "Mesa", "GTK", "PipeWire", "pasta")
    wrong = {name: before[name]["found"] for name in wanted if before[name]["state"] != "ok"}
    if wrong or code:
        sys.exit(f"with everything there, doctor says: {wrong}, and ends with {code}")
    # The portal's service is there, without the desktop's own part that would offer anything.
    if "the service offers none" not in before["Portals"]["found"]:
        sys.exit(f"a bare portal is here, doctor says: {before['Portals']['found']}")
    # A container has no graphics chip unless it is given one.
    chip = "ok" if list(Path("/dev/dri").glob("renderD*")) else "limited"
    expect("render node", "Graphics chip", chip)

    Path(shutil.which("pasta")).unlink()
    expect("pasta removed", "pasta", "limited", "not found")
    delete("org.freedesktop.portal.Desktop.service")
    expect("portal removed", "Portals", "limited", "no portal service")
    server.close()
    expect("PipeWire's server stopped", "PipeWire", "limited", "no server")
    delete("libpipewire-0.3.so*")
    expect("PipeWire's library removed", "PipeWire", "limited", "library")
    delete("*_mesa.json")
    expect("Mesa's EGL removed", "Mesa", "limited", "no EGL driver")
    delete("Gtk-4.0.typelib")
    expect("GTK removed", "GTK", "missing", "not usable")
    Path(shutil.which("bwrap")).unlink()
    expect("bubblewrap removed", "bubblewrap", "missing", "not found")
    if doctor()[0] != 1:
        sys.exit("something is missing, and doctor did not say so by how it ended")
    print("doctor told the truth")


if __name__ == "__main__":
    main(sys.argv[1:])
