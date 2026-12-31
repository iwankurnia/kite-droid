#!/usr/bin/env python3
"""Downloads the apps of known.toml from F-Droid into cache/apps/, and checks each against its pin.

    python3 tests/apps/fetch.py

They are strangers' programs. This only stores them; `tools/kd test apps` runs each in a box of its own.
"""

import argparse
import hashlib
import sys
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KNOWN = ROOT / "tests/apps/known.toml"
APPS = ROOT / "cache/apps"
# F-Droid's own site: the versions it offers now, and where it puts the older ones.
SOURCES = ("https://f-droid.org/repo", "https://f-droid.org/archive")
BLOCK = 1024 * 1024


class Problem(Exception):
    """Something the person can act on."""


def known(path: Path = KNOWN) -> list[dict]:
    return tomllib.loads(path.read_text())["app"]


def package_file(app: dict, folder: Path = APPS) -> Path:
    """Where the app's file is once fetched; the name is F-Droid's."""
    return folder / f"{app['id']}_{app['version_code']}.apk"


def is_pinned_file(path: Path, app: dict) -> bool:
    if not path.is_file() or path.stat().st_size != app["size"]:
        return False
    with path.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest() == app["sha256"]


def fetch(app: dict, folder: Path = APPS) -> Path:
    wanted = package_file(app, folder)
    if is_pinned_file(wanted, app):
        return wanted
    folder.mkdir(parents=True, exist_ok=True)
    partial = wanted.with_suffix(".partial")
    for source in SOURCES:
        address = f"{source}/{wanted.name}"
        print(f"fetch: {address}", flush=True)
        try:
            download(address, partial, app["size"])
        except urllib.error.HTTPError as error:
            if error.code == 404:
                continue
            raise Problem(f"{address}: {error}") from error
        except OSError as error:
            raise Problem(f"{address}: {error}") from error
        if not is_pinned_file(partial, app):
            partial.unlink()
            raise Problem(
                f"{address} is not the file that known.toml pins (size or sha256 differs). It was not kept."
                " Do not change the pin to get past this."
            )
        partial.replace(wanted)
        return wanted
    raise Problem(f"{wanted.name} is on F-Droid neither in the repository nor in the archive")


def download(address: str, into: Path, size: int) -> None:
    """At most `size` bytes and one block: more is another file, and need not be read to know it."""
    with urllib.request.urlopen(address, timeout=60) as response, into.open("wb") as out:
        read = 0
        while read <= size and (block := response.read(BLOCK)):
            read += len(block)
            out.write(block)


def main(words: list[str]) -> int:
    argparse.ArgumentParser(description=__doc__).parse_args(words)
    try:
        apps = known()
        for app in apps:
            fetch(app)
    except (Problem, OSError) as problem:
        print(f"fetch: {problem}", file=sys.stderr)
        return 1
    print(f"fetch: {len(apps)} apps in {APPS.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
