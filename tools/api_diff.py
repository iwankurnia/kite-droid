#!/usr/bin/env python3
"""What differs, between two versions of Android's classes, in what we use of them (build/api.txt): the first
look at how big an update will be (step M9.4, docs/updating-android.md).

`api_diff.py OLD.jar NEW.jar`, each a jar of Android's classes as android-classes.jar is (platform/pins.toml).
An image's own jars hold dex, which this does not read: for those, ApiCheck says what is missing.
"""

import argparse
import importlib.util
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("api_check", ROOT / "tools/api_check.py")
api_check = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = api_check
spec.loader.exec_module(api_check)


class Classes:
    def __init__(self, jar: Path):
        self.archive = zipfile.ZipFile(jar)
        self.held = set(self.archive.namelist())
        self.parsed: dict = {}

    def get(self, name: str):
        if name not in self.parsed:
            entry = f"{name}.class"
            self.parsed[name] = api_check.parse(self.archive.read(entry)) if entry in self.held else None
        return self.parsed[name]

    def shapes(self, owner: str, member: str) -> set[str]:
        """The descriptors under which `owner` has the member, itself or from what it comes from."""
        one = self.get(owner)
        if not one:
            return set()
        found = {descriptor for name, descriptor in one.declares if name == member}
        for above in (one.parent, *one.interfaces):
            if above:
                found |= self.shapes(above, member)
        return found


def changes(used: list[str], old: Classes, new: Classes) -> list[str]:
    found = []
    for line in used:
        head, colon, descriptor = line.partition(":")
        if not colon:
            if bool(old.get(head)) != bool(new.get(head)):
                found.append(f"{'gone' if old.get(head) else 'new'}  {head}")
            continue
        owner, _, member = head.rpartition(".")
        before, after = old.shapes(owner, member), new.shapes(owner, member)
        if (descriptor in before) == (descriptor in after):
            continue
        if descriptor in after:
            found.append(f"new   {line}")
        elif after:
            found.append(f"changed  {line}  now {' '.join(sorted(after))}")
        else:
            found.append(f"gone  {line}")
    return found


def main(words: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("--used", type=Path, default=ROOT / "build/api.txt")
    arguments = parser.parse_args(words)
    used = arguments.used.read_text(encoding="utf-8").split()
    found = changes(used, Classes(arguments.old), Classes(arguments.new))
    print("\n".join([*found, f"{len(found)} of {len(used)} that we use differ"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
