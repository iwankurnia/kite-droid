#!/usr/bin/env python3
"""Unpacks Android's system image and its modules into cache/android. `tools/kd fetch` runs it."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
# Raise it when what is written changes, so that what is there already is made again.
LAYOUT = 2
# All that is taken of the product image: the web view. Its other apps are not ours to run.
WEB_VIEW = "app/webview"
MANIFEST = "manifest.json"
EROFS_MAGIC = b"\xe2\xe1\xf5\xe0"  # at byte 1024
EXT4_MAGIC = b"\x53\xef"  # at byte 1080
# The proof gave every module this number and Android's linkerconfig accepted the list.
MODULE_VERSION = "370000000"


class Problem(Exception):
    """Something the person can act on."""


def run(*command: str) -> str:
    """What the tool wrote to its error output."""
    done = subprocess.run(command, capture_output=True, text=True, errors="replace", check=False)
    if done.returncode:
        raise Problem(f"`{' '.join(command)}` failed:\n{(done.stderr or done.stdout).strip()}")
    return done.stderr


def extract_image(image: Path, into: Path) -> None:
    """The files of an erofs or ext4 image, put into `into`, which does not exist yet."""
    with image.open("rb") as file:
        head = file.read(1082)
    if head[1024:1028] == EROFS_MAGIC:
        run("fsck.erofs", f"--extract={into}", str(image))
    elif head[1080:1082] == EXT4_MAGIC:
        into.mkdir()
        said = run("debugfs", "-R", f'rdump / "{into}"', str(image))
        # debugfs ends with success whatever happened. Without root it cannot give files their old owner,
        # which is wanted: they must belong to whoever starts the box.
        wrong = [
            line
            for line in said.splitlines()
            if line and not line.startswith("debugfs ") and "while changing ownership of" not in line
        ]
        if wrong:
            raise Problem(f"{image.name} did not unpack:\n" + "\n".join(wrong[:10]))
        shutil.rmtree(into / "lost+found", ignore_errors=True)
    else:
        raise Problem(f"{image.name} is neither an erofs nor an ext4 image")
    # Folders stay writable for their owner, so that they can be removed again. Files keep their rights.
    for folder, _, _ in os.walk(into):
        mode = os.stat(folder).st_mode
        if mode & 0o700 != 0o700:
            os.chmod(folder, mode | 0o700)


def open_package(path: Path, shown: str) -> zipfile.ZipFile:
    """A zip archive whose every entry stays inside the folder it would be unpacked into."""
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise Problem(f"{shown} is not a zip archive") from None
    for name in archive.namelist():
        if name.startswith("/") or ".." in PurePosixPath(name).parts:
            archive.close()
            raise Problem(f"{shown}: refused, the entry '{name}' leaves its folder")
    return archive


def take(archive: zipfile.ZipFile, entry: str, into: Path, shown: str) -> None:
    try:
        source = archive.open(entry)
    except KeyError:
        raise Problem(f"{shown} has no {entry}") from None
    with source, into.open("wb") as out:
        shutil.copyfileobj(source, out, 1 << 20)


def unpack_module(package: Path, modules: Path, work: Path) -> None:
    name = package.stem
    image = work / f"{name}.img"
    with open_package(package, package.name) as archive:
        if "original_apex" in archive.namelist():
            # A compressed module: the real package is inside.
            inner = work / f"{name}.apex"
            take(archive, "original_apex", inner, package.name)
            with open_package(inner, f"{package.name}/original_apex") as real:
                take(real, "apex_payload.img", image, package.name)
            inner.unlink()
        else:
            take(archive, "apex_payload.img", image, package.name)
    extract_image(image, modules / name)
    image.unlink()


def module_list(packages: list[Path]) -> str:
    """The list Android's apexd writes at boot; linkerconfig learns the modules from it (T2)."""
    lines = ['<?xml version="1.0" encoding="utf-8"?>', "<apex-info-list>"]
    for package in packages:
        place = f"/system/apex/{package.name}"
        lines.append(
            f'    <apex-info moduleName="{package.stem}" modulePath="{place}"'
            f' preinstalledModulePath="{place}" versionCode="{MODULE_VERSION}" versionName=""'
            ' isFactory="true" isActive="true" lastUpdateMillis="0" provideSharedApexLibs="false"/>'
        )
    return "\n".join([*lines, "</apex-info-list>", ""])


def describe(folder: Path) -> dict[str, dict]:
    """Every file with its size and sha256, every link with where it points."""
    found: dict[str, dict] = {}
    for place, folders, names in os.walk(folder):
        # A link to a folder is listed among the folders, and is not walked into.
        for name in [*names, *(n for n in folders if os.path.islink(os.path.join(place, n)))]:
            path = Path(place) / name
            key = path.relative_to(folder).as_posix()
            if path.is_symlink():
                found[key] = {"link": os.readlink(path)}
                continue
            try:
                with path.open("rb") as file:
                    digest = hashlib.file_digest(file, "sha256").hexdigest()
            except PermissionError:
                raise Problem(f"{key} cannot be read by its own owner") from None
            found[key] = {"size": path.stat().st_size, "sha256": digest}
    return dict(sorted(found.items()))


def source_of(*images: Path) -> dict:
    """Tells one image from another without reading all of it: `fetch.py` has checked what is in it."""
    found = [image.stat() for image in images]
    return {"layout": LAYOUT, "images": [[status.st_size, status.st_mtime_ns] for status in found]}


def take_web_view(image: Path, raw: Path, into: Path) -> None:
    extract_image(image, raw)
    if not (raw / WEB_VIEW).is_dir():
        raise Problem(f"{image.name} has no folder `{WEB_VIEW}`")
    (into / WEB_VIEW).parent.mkdir(parents=True)
    (raw / WEB_VIEW).rename(into / WEB_VIEW)
    remove(raw)


def already(images: list[Path], target: Path) -> bool:
    try:
        written = json.loads((target / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return written.get("source") == source_of(*images)


def remove(folder: Path) -> None:
    if folder.exists():
        shutil.rmtree(folder)


def unpack(image: Path, product: Path, target: Path) -> None:
    """Makes `target` hold `system/`, `apex/`, `product/` and the manifest, all of it or nothing."""
    staging = target.with_name(target.name + ".new")
    old = target.with_name(target.name + ".old")
    remove(staging)
    remove(old)
    staging.mkdir(parents=True)
    try:
        raw, work, modules = staging / "raw", staging / "work", staging / "apex"
        extract_image(image, raw)
        if not (raw / "system").is_dir():
            raise Problem(f"{image.name} has no folder `system`")
        (raw / "system").rename(staging / "system")
        remove(raw)
        take_web_view(product, staging / "raw-product", staging / "product")
        work.mkdir()
        modules.mkdir()
        apex = staging / "system/apex"
        packages = sorted([*apex.glob("*.apex"), *apex.glob("*.capex")], key=lambda path: path.stem)
        if not packages:
            raise Problem(f"{image.name} has no modules in system/apex")
        if len({path.stem for path in packages}) != len(packages):
            raise Problem(f"{image.name} holds a module twice")
        with ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
            list(pool.map(lambda package: unpack_module(package, modules, work), packages))
        remove(work)
        (modules / "apex-info-list.xml").write_text(module_list(packages), encoding="utf-8")
        files = describe(staging)
        written = {"source": source_of(image, product), "files": files}
        (staging / MANIFEST).write_text(json.dumps(written, indent=1) + "\n", encoding="utf-8")
        if target.exists():
            target.rename(old)
        staging.rename(target)
    finally:
        remove(staging)
    remove(old)
    print(f"unpack: {len(packages)} modules and {len(files)} files into {target.name}/", flush=True)


def main(words: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, default=ROOT / "cache/downloads/system.img")
    parser.add_argument("--product", type=Path, default=ROOT / "cache/downloads/product.img")
    parser.add_argument("--into", type=Path, default=ROOT / "cache/android")
    arguments = parser.parse_args(words)
    try:
        if already([arguments.image, arguments.product], arguments.into):
            print("unpack: Android is unpacked already")
            return 0
        print("unpack: taking Android apart (about a minute)", flush=True)
        unpack(arguments.image, arguments.product, arguments.into)
    except (Problem, OSError, zipfile.BadZipFile) as problem:
        print(f"unpack: {problem}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
