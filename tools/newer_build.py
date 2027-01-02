#!/usr/bin/env python3
"""Keeps up with Google's builds (docs/updating-android.md).

`newer_build.py` finds the newest good build of Android's newest release, pins it in a copy of this
repository of its own (build/newer/<build>) and runs the tests there. It commits nothing and changes nothing
outside that copy: a person looks at the new pins and takes them over, or does not.

`newer_build.py --still-there` only asks whether the pinned files still answer, and downloads nothing.
"""

import argparse
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRANCH = "aosp-android-latest-release"
TARGET = "aosp_cf_x86_64_only_phone"
SERVER = "https://ci.android.com/builds"
ANDROID_TOML = Path("host/kitedroid/data/android.toml")
PINS = Path("platform/pins.toml")
IMAGES = ("system", "product")


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"kd_{name}", ROOT / f"platform/{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


downloader = _load("fetch")


def artifact(build: str, name: str) -> str:
    return f"{SERVER}/submitted/{build}/{TARGET}-userdebug/latest/view/{name}"


def latest() -> str:
    """The number of the newest build of the branch that Google's machines made without fault."""
    address = f"{SERVER}/latest/branches/{BRANCH}/targets/{TARGET}-userdebug/view/BUILD_INFO"
    with downloader.open_url(address) as answer:
        found = re.search(r"/submitted/(\d+)/", answer.geturl())
    if not found:
        raise downloader.Problem(f"the server names no newest build: {address}")
    return found[1]


def answers(url: str) -> None:
    """Asks for the first byte of the file that a build page names, and reads none of it."""
    part = downloader.Part(url.rpartition("/")[2], url, "", "", 0, "", "dev", via="build-page")
    with downloader.open_url(downloader.address(part), 0, 0) as answer:
        if answer.status != 206:
            raise downloader.Problem(f"{part.name}: the server does not give out parts of files")


def still_there(root: Path = ROOT) -> int:
    builds = tomllib.loads((root / ANDROID_TOML).read_text(encoding="utf-8"))["build"]
    gone = 0
    for build in builds:
        try:
            answers(build["url"])
            print(f"build {build['build']}: still there")
        except (downloader.Problem, *downloader.NETWORK_ERRORS) as problem:
            gone += 1
            # GitHub shows such a line at the top of the run.
            print(f"::error::build {build['build']}: {problem}")
    if gone:
        print("See docs/updating-android.md: pin a newer build.")
    return 1 if gone else 0


def measured(url: str, into: Path, member: str = "") -> dict:
    """Downloads a file that has no pin yet, or one out of an archive, and says what its pin would be."""
    name = Path(member or url).name
    part = downloader.Part(name, url, name, "", 0, "", "dev", member=member, via="build-page")
    where = downloader.address(part)
    remote = downloader.Remote(where)
    if member:
        with zipfile.ZipFile(remote) as archive:
            info = archive.getinfo(member)
        size, packed = info.file_size, info.compress_size
    else:
        size, packed = remote.length, 0
    part = downloader.Part(
        name, url, name, "", size, "", "dev", member=member, via="build-page", packed=packed
    )
    partial, target = into / f"{name}.part", into / name
    found = downloader.download(part, partial, 1.0)
    if found:
        downloader.unpack_member(part, partial, found, target)
        partial.unlink()
    else:
        partial.replace(target)
    return {"sha256": downloader.checksum(target), "size": size, "packed": packed}


def pinned_section(text: str, section: str, made: dict) -> str:
    """pins.toml with this section's checksum and size replaced, and everything else as it was."""
    start = text.index(f"[{section}]\n")
    end = text.find("\n\n", start)
    end = len(text) if end < 0 else end
    block = re.sub(r'sha256 = "[0-9a-f]+"', f'sha256 = "{made["sha256"]}"', text[start:end])
    block = re.sub(r"size = [0-9_]+", f"size = {made['size']:_}", block)
    return text[:start] + block + text[end:]


def build_entry(build: str, made: dict) -> str:
    url = artifact(build, f"{TARGET}-target_files-{build}.zip")
    # Split as the entries that are there, or the line is longer than we allow.
    head, _, file = url.rpartition("/")
    lines = [
        "[[build]]",
        f'build = "{build}"',
        f'name = "Android 17 (Google\'s build {build})"',
        f'url = """\\\n{head}/\\\n{file}"""',
        'via = "build-page"',
    ]
    for image in IMAGES:
        one = made[image]
        lines += [
            "",
            f"[build.{image}]",
            f'member = "IMAGES/{image}.img"',
            f'sha256 = "{one["sha256"]}"',
            f"size = {one['size']:_}",
            f"packed = {one['packed']:_}",
        ]
    return "\n".join(lines) + "\n"


def pin(copy: Path, build: str, made: dict) -> None:
    """Names the build in the copy: first in android.toml, and as the tests' Android in pins.toml."""
    android = copy / ANDROID_TOML
    text = android.read_text(encoding="utf-8")
    at = text.index("\n[[build]]\n") + 1
    android.write_text(text[:at] + build_entry(build, made) + "\n" + text[at:], encoding="utf-8")

    pins = copy / PINS
    text = pins.read_text(encoding="utf-8")
    old = re.search(r"/submitted/(\d+)/", text)[1]
    text = text.replace(old, build)
    for name in ("system", "product", "manifest", "sbom"):
        text = pinned_section(text, f"android-dev.{name}", made[name])
    pins.write_text(text, encoding="utf-8")


def newest(copy: Path, build: str) -> None:
    """A copy of the repository's last commit with the build downloaded and pinned."""
    if copy.exists():
        raise downloader.Problem(f"{copy} is there already: look at it, then remove it")
    copy.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "clone", "--quiet", "--no-hardlinks", str(ROOT), str(copy)], check=True)
    downloads = copy / "cache/downloads"
    downloads.mkdir(parents=True)
    android = tomllib.loads((copy / PINS).read_text(encoding="utf-8"))["android-dev"]
    # What else is pinned and here already is linked in, not fetched again. Nothing writes into these files.
    theirs = {one["file"] for one in android.values()}
    for file in (ROOT / "cache/downloads").glob("*"):
        if file.is_file() and file.name not in theirs:
            os.link(file, downloads / file.name)
    archive = artifact(build, f"{TARGET}-target_files-{build}.zip")
    made = {image: measured(archive, downloads, f"IMAGES/{image}.img") for image in IMAGES}
    made["manifest"] = measured(artifact(build, f"manifest_{build}.xml"), downloads)
    (downloads / f"manifest_{build}.xml").replace(downloads / "manifest.xml")
    made["sbom"] = measured(artifact(build, "sbom/sbom.spdx.json"), downloads)
    pin(copy, build, made)


def main(words: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--still-there", action="store_true", help="only ask for the pinned files")
    parser.add_argument("--build", help="this build instead of the newest")
    parser.add_argument("--only", help="run `kd test ONLY` in place of all tests")
    arguments = parser.parse_args(words)
    if arguments.still_there:
        return still_there()
    try:
        build = arguments.build or latest()
        if not build.isdigit():
            raise downloader.Problem(f"a build is a number, not {build!r}")
        known = tomllib.loads((ROOT / ANDROID_TOML).read_text(encoding="utf-8"))["build"]
        if build in [one["build"] for one in known]:
            print(f"The newest build is {build}, which is pinned already.")
            return 0
        copy = ROOT / "build/newer" / build
        print(f"Build {build} is not pinned. Fetching it into {copy}.")
        newest(copy, build)
    except (downloader.Problem, *downloader.NETWORK_ERRORS) as problem:
        print(f"newer_build.py: {problem}", file=sys.stderr)
        return 1
    test = ["test", arguments.only] if arguments.only else ["test"]
    for step in (["fetch"], ["build"], test):
        if subprocess.run([str(copy / "tools/kd"), *step], cwd=copy, check=False).returncode:
            print(f"Build {build} failed `kd {' '.join(step)}` in {copy}. It is not to be named.")
            return 1
    ran = f"`kd {' '.join(test)}`" + ("" if not arguments.only else " (not all tests: run `kd test` too)")
    print(f"Build {build} passed {ran}. Its pins are in {copy}:")
    subprocess.run(["git", "-C", str(copy), "diff", "--stat"], check=False)
    return 0


if __name__ == "__main__":
    shutil.which("git") or sys.exit("newer_build.py needs git")
    sys.exit(main(sys.argv[1:]))
