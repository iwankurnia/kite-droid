#!/usr/bin/env python3
"""Fails if a file of the desktop's side needs a glibc newer than the oldest one we support (D7)."""

import re
import subprocess
import sys
from pathlib import Path

NEWEST = (2, 36)
# A line of `objdump -T` that ends in a version of glibc and a name. Old binutils leave out the brackets.
VERSIONED = re.compile(r"\s\(?(GLIBC_\w[\w.]*)\)?\s+(?:\.\w+\s+)?(\S+)$")


def too_new(table: str) -> list[tuple[str, str]]:
    """Name and version of each symbol in the output of `objdump -T` that the oldest glibc does not have."""
    found = []
    for line in table.splitlines():
        if match := VERSIONED.search(line):
            version, name = match.groups()
            number = version.removeprefix("GLIBC_")
            # What is not a number (GLIBC_PRIVATE) holds for one glibc only.
            if not re.fullmatch(r"[\d.]+", number) or tuple(map(int, number.split("."))) > NEWEST:
                found.append((name, version))
    return found


def symbols(file: Path) -> str:
    command = ["objdump", "-T", str(file)]
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    if done.returncode:
        raise OSError(f"`{' '.join(command)}` failed: {done.stderr.strip()}")
    return done.stdout


def main(words: list[str]) -> int:
    oldest = f"GLIBC_{'.'.join(map(str, NEWEST))}"
    if not words:
        print("glibc_check: no files were given, so nothing was checked.", file=sys.stderr)
        return 2
    failed = False
    for word in words:
        try:
            found = too_new(symbols(Path(word)))
        except OSError as error:
            print(f"glibc_check: {error}", file=sys.stderr)
            return 2
        for name, version in found:
            print(f"{word}: {name} needs {version}, newer than {oldest}", file=sys.stderr)
        if found:
            failed = True
        else:
            print(f"{word}: nothing newer than {oldest}")
    if failed:
        print(
            "glibc_check: this would not load on every distribution D7 names. Use something older.",
            file=sys.stderr,
        )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
