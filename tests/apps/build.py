#!/usr/bin/env python3
"""Builds our own test apps into build/tests: resources with aapt2, code with javac and D8, signed with a key
that is made here and thrown away. `tools/kd build` runs it."""

import argparse
import copy
import functools
import importlib.util
import secrets
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APPS = ROOT / "tests/apps"
# From `tools/kd fetch` (platform/pins.toml).
AAPT2 = ROOT / "cache/downloads/aapt2.jar"
APKSIG = ROOT / "cache/downloads/apksig.jar"


def runtime_build():
    """runtime/java/build.py, which knows how Java becomes dex here."""
    specification = importlib.util.spec_from_file_location("runtime_build", ROOT / "runtime/java/build.py")
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


@functools.cache
def compiled(name: str) -> dict[str, tuple[zipfile.ZipInfo, bytes]]:
    """The parts of the app, by name, not signed yet. Made once: a test may want several packages of them."""
    java = runtime_build()
    for needed in (AAPT2, APKSIG, java.ANDROID, java.R8):
        if not needed.exists():
            raise java.Problem(f"{needed.name} is not there: run tools/kd fetch first")
    source = APPS / name
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        aapt2 = work / "aapt2"
        with zipfile.ZipFile(AAPT2) as tools:
            aapt2.write_bytes(tools.read("aapt2"))
        aapt2.chmod(0o755)
        java.run(str(aapt2), "compile", "--dir", str(source / "res"), "-o", str(work / "res.zip"))
        linked, generated = work / "linked.apk", work / "generated"
        java.run(
            str(aapt2),
            "link",
            "-I",
            str(java.ANDROID),
            "--manifest",
            str(source / "AndroidManifest.xml"),
            "--java",
            str(generated),
            "-o",
            str(linked),
            str(work / "res.zip"),
        )
        classes = work / "classes"
        classes.mkdir()
        sources = sorted([*(source / "java").rglob("*.java"), *generated.rglob("*.java")])
        java.compile_java(sources, classes)
        java.dex(classes, work / "dex.jar")
        # As aapt2 packed them: the resource table must stay as it is, not compressed.
        with zipfile.ZipFile(linked) as parts:
            found = {entry.filename: (entry, parts.read(entry)) for entry in parts.infolist()}
        with zipfile.ZipFile(work / "dex.jar") as dex:
            found["classes.dex"] = (zipfile.ZipInfo("classes.dex"), dex.read("classes.dex"))
        return found


def build(
    name: str,
    into: Path,
    manifest: Callable[[bytes], bytes] | None = None,
) -> Path:
    """The app of tests/apps/`name` as `into`/`name`.apk.

    `manifest` may change the compiled manifest before the app is signed: that is how a test gets a package
    that aapt2 would refuse to make.
    """
    java = runtime_build()
    parts = compiled(name)
    into.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        whole = work / "whole.apk"
        with zipfile.ZipFile(whole, "w") as apk:
            for entry, data in parts.values():
                changes = manifest and entry.filename == "AndroidManifest.xml"
                apk.writestr(copy.copy(entry), manifest(data) if changes else data)
        signed = into / f"{name}.apk"
        signed.unlink(missing_ok=True)
        sign(java, work, whole, signed)
    # Read-only, as a phone shows an app its package: Android loads no class from a file it can write (T61).
    signed.chmod(0o444)
    return signed


def sign(java, work: Path, unsigned: Path, signed: Path) -> None:
    """With a key that lives as long as this build: nothing to keep, and nothing that could get out."""
    keys, password = work / "key.p12", secrets.token_hex(16)
    keytool = [
        "keytool",
        "-genkeypair",
        "-keystore",
        str(keys),
        "-storetype",
        "PKCS12",
        "-storepass",
        password,
        "-alias",
        "test",
        "-keyalg",
        "EC",
        "-groupname",
        "secp256r1",
        "-validity",
        "3650",
        "-dname",
        "CN=kite-droid test",
    ]
    # It tells of every key it makes: only its complaints are of interest.
    made = subprocess.run(keytool, capture_output=True, text=True, check=False)
    if made.returncode:
        raise java.Problem(f"keytool made no key: {made.stdout}{made.stderr}")
    classes = work / "sign"
    javac = ["javac", "-Xlint:all", "-Werror", "-d", str(classes), "-classpath", str(APKSIG)]
    java.run(*javac, str(APPS / "Sign.java"))
    partial = signed.with_suffix(".partial")
    classpath = f"{APKSIG}:{classes}"
    java.run("java", "-classpath", classpath, "Sign", str(keys), password, str(unsigned), str(partial))
    shutil.move(partial, signed)


def main(words: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--into", type=Path, default=ROOT / "build/tests")
    arguments = parser.parse_args(words)
    java = runtime_build()
    try:
        for source in sorted(path.parent for path in APPS.glob("*/AndroidManifest.xml")):
            apk = build(source.name, arguments.into)
            print(f"build: test app {apk.name}, {apk.stat().st_size} bytes", flush=True)
    except (java.Problem, OSError) as problem:
        print(f"build: {problem}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
