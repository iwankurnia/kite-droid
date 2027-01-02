"""Fetches the sources of the translator: only the commits and folders that sources.toml names.

The whole of Android's sources would be some 100 GB; these are about 5. A project is fetched into a folder
beside its place, changed as changes.toml says, and then moved there, so what has a place is always complete.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
# In each fetched project: what it was made from, so that a change of commit, folders or changes fetches it
# again.
MARK = ".kite-droid"
# Git keeps its own, packed copy of everything. Nothing here needs it once the files are there.
GIT = ".git"


class FetchError(Exception):
    """Something could not be fetched or changed; the message says what, and the build stops."""


def recipe(project: dict, changes: list[dict]) -> str:
    """One text that differs whenever the project's files would differ."""
    text = json.dumps([project, changes], sort_keys=True)
    return f"{project['commit']} {hashlib.sha256(text.encode()).hexdigest()}"


def git(folder: Path, *words: str) -> str:
    done = subprocess.run(["git", "-C", str(folder), *words], capture_output=True, text=True, check=False)
    if done.returncode:
        raise FetchError(f"git {words[0]} in {folder} failed: {done.stderr.strip()[-500:]}")
    return done.stdout.strip()


def fetch(project: dict, into: Path) -> None:
    git(into, "init", "--quiet")
    git(into, "remote", "add", "origin", project["url"])
    # Files are then asked for only when they are checked out, which is what makes `only` save anything.
    git(into, "config", "remote.origin.promisor", "true")
    git(into, "config", "remote.origin.partialclonefilter", "blob:none")
    if project.get("only"):
        git(into, "sparse-checkout", "set", "--no-cone", *project["only"])
    git(into, "fetch", "--quiet", "--depth", "1", "--filter=blob:none", "origin", project["commit"])
    git(into, "checkout", "--quiet", "FETCH_HEAD")
    # Git checks what it gets against the commit's name, which is a checksum.
    if git(into, "rev-parse", "HEAD") != project["commit"]:
        raise FetchError(f"{project['path']}: not the commit that was asked for")
    shutil.rmtree(into / GIT)


def change(folder: Path, changes: list[dict]) -> None:
    for entry in changes:
        for name, times in entry["files"].items():
            path = folder / name
            text = path.read_text(encoding="utf-8")
            found = text.count(entry["old"])
            if found != times:
                raise FetchError(
                    f"{entry['project']}/{name}: {entry['old']!r} is there {found} times, not {times}"
                )
            path.write_text(text.replace(entry["old"], entry["new"]), encoding="utf-8")


def bring(project: dict, changes: list[dict], root: Path) -> bool:
    """True when the project was fetched; False when it was there already."""
    place = root / project["path"]
    wanted = recipe(project, changes)
    mark = place / MARK
    if mark.is_file() and mark.read_text(encoding="utf-8") == wanted:
        return False
    fresh = place.with_name(place.name + ".new")
    shutil.rmtree(fresh, ignore_errors=True)
    fresh.mkdir(parents=True)
    fetch(project, fresh)
    change(fresh, changes)
    (fresh / MARK).write_text(wanted, encoding="utf-8")
    shutil.rmtree(place, ignore_errors=True)
    fresh.rename(place)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("into", type=Path, help="the folder for the sources")
    into = parser.parse_args().into
    projects = tomllib.loads((HERE / "sources.toml").read_text(encoding="utf-8"))["project"]
    changes = tomllib.loads((HERE / "changes.toml").read_text(encoding="utf-8"))["change"]
    unknown = {entry["project"] for entry in changes} - {project["path"] for project in projects}
    try:
        if unknown:
            raise FetchError(f"changes.toml names projects that are not in sources.toml: {sorted(unknown)}")
        for project in projects:
            own = [entry for entry in changes if entry["project"] == project["path"]]
            if bring(project, own, into):
                print(f"fetched {project['path']}", flush=True)
    except FetchError as error:
        print(f"translator: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
