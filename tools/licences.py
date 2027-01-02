#!/usr/bin/env python3
"""What our package holds, under what licence, and that nothing of Android's is in it (step M9.4).

`licences.py` checks what a package would hold, taken from this copy of the repository after `kd build`.
`licences.py FOLDER` checks a package laid out in FOLDER, as this repository is. It fails for a file with no
licence here, and for one that is Android's, or is of a kind that is only ever made from Android's files.
"""

import argparse
import fnmatch
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

MIT = "MIT (kite-droid)"
MEDIA = "MIT (kite-droid), with FFmpeg (LGPL-2.1-or-later), dav1d (BSD-2) and libopus (BSD-3) linked in"

# What a package holds: a pattern (`*` does not pass a `/`) and the licence. packaging/NOTICE says the same
# in words. Whatever matches none of these has no licence and stops the check.
HOLDS = {
    "LICENSE": MIT,
    "packaging/NOTICE": MIT,
    "packaging/apparmor/*": MIT,
    "packaging/systemd/*": MIT,
    "packaging/completions/*": MIT,
    "packaging/archive/install.sh": MIT,
    "host/kite-droid": MIT,
    "host/kitedroid/*.py": MIT,
    "host/kitedroid/backends/*.py": MIT,
    "host/kitedroid/door/*.py": MIT,
    "host/kitedroid/ui/*.py": MIT,
    "host/kitedroid/data/*.toml": MIT,
    "platform/*.py": MIT,
    "platform/*.sh": MIT,
    "platform/*.toml": MIT,
    # Names, sizes and licences of the files of Android's that are kept; none of their content.
    "platform/files.tsv": MIT,
    "build/kite-droid.jar": MIT,
    "build/native/*.so": MIT,
    "build/bridge/kd_host": MIT,
    "build/bridge/*.so": MIT,
    "build/bridge/libkd_media.so": MEDIA,
    "build/bridge/licenses/*": "the licence texts themselves, and our build script",
}
# In the folders above, and for tests only.
NOT_HELD = ("build/native/*_fixture.so",)
# Ours, but built with something read out of Android's files. Whether that is "made from them" in the
# licences' sense is a question for the owner (packaging/NOTICE); they are named at every run.
READ_FROM_ANDROID = {
    "build/native/libkd_ndk_media.so": "the names of libmediandk.so's functions (tools/ndk_calls.py)",
    "build/native/libkd_redirect.so": "the shapes of native methods of Android's classes (android-all's jar)",
}
# Android's files and what is made of them: none is ever in a package, whatever its name says.
THEIRS = (".apk", ".apex", ".capex", ".img", ".art", ".oat", ".odex", ".vdex", ".dex", ".jar", ".prof")
MAGIC = (b"dex\n", b"art\n", b"oat\n", b"vdex")


def _matches(name: str, pattern: str) -> bool:
    parts, wanted = name.split("/"), pattern.split("/")
    return len(parts) == len(wanted) and all(map(fnmatch.fnmatchcase, parts, wanted))


def licence_of(name: str) -> str | None:
    """The licence of a file at this place in a package; of the patterns that fit, the most exact."""
    if any(_matches(name, one) for one in NOT_HELD):
        return None
    fits = [pattern for pattern in HOLDS if _matches(name, pattern)]
    return HOLDS[min(fits, key=lambda one: one.count("*"))] if fits else None


def would_hold(root: Path = ROOT) -> list[str]:
    found = {path for pattern in HOLDS for path in root.glob(pattern) if path.is_file()}
    names = (path.relative_to(root).as_posix() for path in found)
    return sorted(name for name in names if licence_of(name))


def _digest(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def faults(folder: Path, names: list[str], android: list[Path]) -> list[str]:
    """What is wrong with a package of these files. `android`: folders of Android's files, or made of them."""
    sizes: dict[int, list[Path]] = {}
    for place in android:
        for path in place.rglob("*"):
            if not path.is_symlink() and path.is_file() and path.stat().st_size:
                sizes.setdefault(path.stat().st_size, []).append(path)
    found = []
    for name in names:
        path = folder / name
        if path.is_symlink():
            found.append(f"{name}: a link; a package holds files")
            continue
        if not licence_of(name):
            found.append(f"{name}: has no licence (tools/licences.py)")
        with path.open("rb") as file:
            start = file.read(4)
        if name != "build/kite-droid.jar" and (name.endswith(THEIRS) or start in MAGIC):
            found.append(f"{name}: of a kind that only Android's files, or what is made of them, have")
        same = sizes.get(path.stat().st_size, [])
        if same and (ours := _digest(path)) and any(_digest(other) == ours for other in same):
            found.append(f"{name}: is one of Android's files, or made from them")
    return found


def main(words: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("folder", nargs="?", type=Path)
    folder = parser.parse_args(words).folder
    names = (
        sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_symlink() or p.is_file())
        if folder
        else would_hold()
    )
    android = [ROOT / "cache/android", ROOT / "cache/prepared"]
    if not android[0].is_dir():
        # Without them a copy under a name of ours would pass.
        print("licences.py: cache/android is not here: run tools/kd build", file=sys.stderr)
        return 1
    if not folder and "build/kite-droid.jar" not in names:
        print("licences.py: nothing is built: run tools/kd build", file=sys.stderr)
        return 1
    found = faults(folder or ROOT, names, android)
    for fault in found:
        print(fault)
    for name, what in READ_FROM_ANDROID.items():
        if name in names:
            print(f"note: {name} holds {what}")
    print(f"{len(names)} files, {len(found)} faults")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
