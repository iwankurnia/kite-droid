#!/usr/bin/env python3
"""Install, `doctor`, `setup`, install an app, see it drawn on a hidden desktop, remove (step M10.2).

It runs as root in a fresh container of one system, after `start.sh` has installed the package: never on a
person's computer. What a person does is done as a new user without rights.
"""

import hashlib
import json
import os
import pwd
import shutil
import subprocess
import sys
import time
from pathlib import Path

SOURCE = Path("/src")
ANDROID = SOURCE / "cache/android"
APP = SOURCE / "build/tests/hello.apk"
APP_ID = "org.kitedroid.hello"
PERSON = "person"
# A whole Android app starts, on the processor.
PATIENCE = 120

# The hidden desktop, per system: what is installed for the test alone, after the package.
DESKTOP = {
    "debian": "apt-get install -y -qq --no-install-recommends sway grim dbus",
    "ubuntu": "apt-get install -y -qq --no-install-recommends sway grim dbus",
    "fedora": "dnf install -y -q --setopt=install_weak_deps=False sway grim dbus-daemon",
    "arch": "pacman -S --noconfirm sway grim dbus",
}
FILES = {
    "debian": "dpkg -L kite-droid",
    "ubuntu": "dpkg -L kite-droid",
    "fedora": "rpm -ql kite-droid",
    "arch": "pacman -Qlq kite-droid",
}
REMOVE = {
    "debian": "apt-get remove -y kite-droid",
    "ubuntu": "apt-get remove -y kite-droid",
    "fedora": "dnf remove -y kite-droid",
    "arch": "pacman -R --noconfirm kite-droid",
}
# Containers cannot name a computer, even one in a new space, and are not to be weakened for it. This stands
# before bwrap and leaves that one word out; the rest of the box is the installed one.
SHIM = """#!/usr/bin/python3
import os, sys

def plain(words):
    at = words.index("--hostname") if "--hostname" in words else None
    return words if at is None else words[:at] + words[at + 2 :]

words = plain(sys.argv[1:])
# The box's options usually come through a descriptor, each ended by a zero byte.
if "--args" in words:
    at = words.index("--args") + 1
    with os.fdopen(int(words[at]), "rb") as given:
        options = given.read().decode().split("\\0")[:-1]
    changed = os.memfd_create("args", 0)
    os.write(changed, "".join(one + "\\0" for one in plain(options)).encode())
    os.lseek(changed, 0, os.SEEK_SET)
    words[at] = str(changed)
os.execv("{real}", ["{real}", *words])
"""
# Runs as the person: a sway that nobody sees, the app in it, its picture, and the end.
SHOW = """
set -eu
export WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1 WLR_RENDERER=pixman
printf 'output HEADLESS-1 resolution 1280x800\\ndefault_border none\\n' >"$HOME/sway.conf"
printf 'exec echo "$WAYLAND_DISPLAY $SWAYSOCK" > "%s/ready"\\n' "$XDG_RUNTIME_DIR" >>"$HOME/sway.conf"
sway -c "$HOME/sway.conf" >"$HOME/sway.log" 2>&1 &
sway=$!
n=0
until [ -s "$XDG_RUNTIME_DIR/ready" ]; do
    n=$((n + 1)); [ "$n" -lt 100 ] || { cat "$HOME/sway.log"; exit 1; }
    sleep 0.2
done
read -r WAYLAND_DISPLAY SWAYSOCK <"$XDG_RUNTIME_DIR/ready"
export WAYLAND_DISPLAY SWAYSOCK
kite-droid run {app}
n=0
until swaymsg -t get_tree | grep -q '"app_id": "[^"]*{app}'; do
    n=$((n + 1))
    if [ "$n" -ge {patience} ]; then
        swaymsg -t get_tree; kite-droid logs {app}; exit 1
    fi
    sleep 1
done
sleep 5
grim -t ppm "$HOME/screen.ppm"
kite-droid stop {app}
kill "$sway"
"""


def check(holds: bool, what: str) -> None:
    print(f"{'ok  ' if holds else 'FAIL'} {what}", flush=True)
    if not holds:
        sys.exit(1)


def root(command: str) -> str:
    done = subprocess.run(command.split(), capture_output=True, text=True, check=False)
    if done.returncode:
        print(done.stdout[-3000:] + done.stderr[-3000:])
        check(False, command)
    return done.stdout + done.stderr


class Person:
    def __init__(self) -> None:
        root(f"useradd --create-home --shell /bin/sh {PERSON}")
        self.entry = pwd.getpwnam(PERSON)
        self.home = Path(self.entry.pw_dir)
        runtime = Path("/run/person")
        runtime.mkdir(mode=0o700)
        os.chown(runtime, self.entry.pw_uid, self.entry.pw_gid)
        self.environment = {
            "HOME": str(self.home),
            "USER": PERSON,
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "XDG_RUNTIME_DIR": str(runtime),
            "LANG": "C.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        }

    def run(self, words: list[str], seconds: int = 900) -> subprocess.CompletedProcess:
        return subprocess.run(
            words,
            env=self.environment,
            user=self.entry.pw_uid,
            group=self.entry.pw_gid,
            extra_groups=[],
            cwd=self.home,
            capture_output=True,
            text=True,
            timeout=seconds,
            check=False,
        )

    def does(self, words: list[str], what: str) -> str:
        done = self.run(words)
        if done.returncode:
            print(done.stdout[-4000:] + done.stderr[-4000:])
        check(done.returncode == 0, what)
        return done.stdout


def androids(files: list[Path]) -> list[str]:
    """Which of these are Android's files, or of a kind that only they have."""
    sizes: dict[int, list[Path]] = {}
    for path in ANDROID.rglob("*"):
        if not path.is_symlink() and path.is_file() and path.stat().st_size:
            sizes.setdefault(path.stat().st_size, []).append(path)
    found = []
    for path in files:
        same = sizes.get(path.stat().st_size, [])
        digest = hashlib.sha256(path.read_bytes()).digest() if same else b""
        if any(hashlib.sha256(other.read_bytes()).digest() == digest for other in same):
            found.append(str(path))
        with path.open("rb") as file:
            start = file.read(4)
        theirs = (".apk", ".apex", ".img", ".art", ".oat", ".vdex", ".dex")
        if path.name.endswith(theirs) or start in (b"dex\n", b"art\n", b"oat\n", b"vdex"):
            found.append(str(path))
    return found


def drawn(picture: Path) -> int:
    """How many colours the screen shows: an empty desktop has one or two."""
    data = picture.read_bytes()
    _, width, height, _, pixels = data.split(None, 4)
    assert len(pixels) >= int(width) * int(height) * 3
    return len({pixels[at : at + 3] for at in range(0, len(pixels), 3 * 7)})


def own_files(listed: str) -> list[Path]:
    return [path for path in map(Path, listed.split("\n")) if path.is_file() and not path.is_symlink()]


def leftovers() -> list[str]:
    others = " -o ".join(f"-path {path}" for path in ("/src", "/downloads", "/home", "/proc", "/run/person"))
    ours = "-name *kite-droid* -o -name *kitedroid*"
    return root(f"find / -xdev ( {others} ) -prune -o ( {ours} ) -print").split()


def main(system: str) -> int:
    check(APP.is_file(), "the test app is built")
    listed = root(FILES[system])
    files = own_files(listed)
    total = sum(path.stat().st_size for path in files)
    check(bool(files), f"installed: {len(files)} files, {total / 1e6:.1f} MB")
    check(not androids(files), "nothing of Android's is among them")

    check(not Path("/usr/lib/kite-droid/microg").exists(), "microG's package is not there, and is not needed")

    person = Person()
    report = person.does(["kite-droid", "doctor", "--json"], "`kite-droid doctor` runs")
    checks = json.loads(report)
    checks = checks.get("checks", checks) if isinstance(checks, dict) else checks
    missing = [one for one in checks if one["state"] == "missing"]
    for one in checks:
        if one["state"] != "ok":
            print(f"     {one['state']}: {one['name']}: {one['found']}")
    check(not missing, "`doctor` finds nothing missing")

    own = Path("/usr/lib/kite-droid/bwrap")
    check(own.exists() == (system == "ubuntu"), "its own bwrap is there on Ubuntu alone")
    shutil.move("/usr/bin/bwrap", "/usr/bin/bwrap.real")
    for place, real in ((Path("/usr/bin/bwrap"), "/usr/bin/bwrap.real"), (own, "/usr/bin/bwrap.real")):
        if place == own and not own.exists():
            continue
        place.write_text(SHIM.replace("{real}", real))
        place.chmod(0o755)

    began = time.monotonic()
    person.does(["kite-droid", "setup", "--yes", "--from", "/downloads"], "`setup` takes a copy of Android")
    person.does(["kite-droid", "install", str(APP), "--yes"], "the test app installs")
    print(f"     {time.monotonic() - began:.0f} s", flush=True)

    root(DESKTOP[system])
    # Arch gives it a right to run with priority, which a container may not give on. A copy has none.
    shutil.copyfile("/usr/bin/sway", "/usr/local/bin/sway")
    Path("/usr/local/bin/sway").chmod(0o755)
    script = person.home / "show.sh"
    script.write_text(SHOW.replace("{app}", APP_ID).replace("{patience}", str(PATIENCE)))
    shown = person.run(["dbus-run-session", "sh", str(script)])
    if shown.returncode:
        print(shown.stdout[-6000:] + shown.stderr[-3000:])
        print(person.run(["kite-droid", "logs", APP_ID]).stdout[-3000:])
    check(shown.returncode == 0, "the app opens a window on the hidden desktop")
    check(drawn(person.home / "screen.ppm") > 20, "and something is drawn in it")

    # As it was, so that removing removes what the package brought.
    if own.exists():
        shutil.copyfile("/usr/bin/bwrap.real", own)
    shutil.move("/usr/bin/bwrap.real", "/usr/bin/bwrap")
    said = root(REMOVE[system])
    check(".local/share/kite-droid" in said, "removing says where apps and data are")
    left = leftovers()
    check(not left, f"nothing of ours is left in system folders {left[:10]}")
    data = person.home / ".local/share/kite-droid"
    check((data / "apps" / APP_ID).is_dir(), "the person's app and data are kept")
    check((data / "android/current").exists(), "the fetched Android is kept")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
