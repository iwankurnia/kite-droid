#!/usr/bin/env python3
"""Builds our own test apps into build/tests: resources with aapt2, code with javac and D8, signed with a key
that is made here and thrown away. `tools/kd build` runs it."""

import argparse
import copy
import functools
import importlib.util
import secrets
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APPS = ROOT / "tests/apps"
ARM64 = ROOT / "build/arm64"
# From `tools/kd fetch` (platform/pins.toml).
AAPT2 = ROOT / "cache/downloads/aapt2.jar"
APKSIG = ROOT / "cache/downloads/apksig.jar"
ANDROID_LIBRARIES = ROOT / "cache/android/system/lib64"
BIONIC = ROOT / "cache/android/apex/com.android.runtime/lib64/bionic"
# Android maps a library straight out of the package, so it starts on a page there.
PAGE = 16384


def runtime_build():
    """runtime/java/build.py, which knows how Java becomes dex here."""
    specification = importlib.util.spec_from_file_location("runtime_build", ROOT / "runtime/java/build.py")
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def compile_c(java, source: Path, library: Path) -> None:
    """An app's native code, for Bionic and with no NDK, as runtime/native/Makefile does it for ours."""
    found = subprocess.run(["gcc", "-print-file-name=include"], capture_output=True, text=True, check=True)
    # GCC's own headers and those we wrote: no glibc header can be found.
    headers = ["-nostdinc", "-isystem", found.stdout.strip(), "-I", str(ROOT / "runtime/native/include")]
    flags = ["-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-ffreestanding", "-fno-stack-protector"]
    flags += ["-U_FORTIFY_SOURCE", "-fPIC", "-fvisibility=hidden", "-shared", "-nostdlib"]
    linker = f"-Wl,--hash-style=both,-z,max-page-size={PAGE},-z,defs,-soname,{library.name}"
    beside = f"-Wl,-rpath-link,{BIONIC}:{ANDROID_LIBRARIES},--allow-shlib-undefined"
    libraries = [ANDROID_LIBRARIES / "libandroid.so", ANDROID_LIBRARIES / "libnativewindow.so"]
    libraries += [ANDROID_LIBRARIES / "liblog.so", BIONIC / "libc.so"]
    # Sound in C and C++: the box's own libaaudio.so and libOpenSLES.so answer these names (docs/sound.md).
    libraries += [
        ANDROID_LIBRARIES / "libaaudio.so",
        ANDROID_LIBRARIES / "libOpenSLES.so",
        BIONIC / "libm.so",
    ]
    command = ["gcc", *flags, *headers, linker, beside, *map(str, sorted(source.glob("*.c")))]
    java.run(*command, *map(str, libraries), "-o", str(library))


@functools.cache
def compiled(name: str, version: int = 1) -> dict[str, tuple[zipfile.ZipInfo, bytes]]:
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
            "--version-code",
            str(version),
            "--replace-version",
            "--java",
            str(generated),
            "-o",
            str(linked),
            str(work / "res.zip"),
        )
        classes = work / "classes"
        classes.mkdir()
        stubs = work / "stubs"
        stubs.mkdir()
        java.compile_java(sorted((ROOT / "runtime/stubs").rglob("*.java")), stubs)
        sources = sorted([*(source / "java").rglob("*.java"), *generated.rglob("*.java")])
        # Android's classes carry annotations that are not there to read: an app that names one of them,
        # as any app may, is no fault.
        java.compile_java(sources, classes, (stubs,), lint="all,-classfile")
        java.dex(classes, work / "dex.jar")
        # As aapt2 packed them: the resource table must stay as it is, not compressed.
        with zipfile.ZipFile(linked) as parts:
            found = {entry.filename: (entry, parts.read(entry)) for entry in parts.infolist()}
        with zipfile.ZipFile(work / "dex.jar") as dex:
            found["classes.dex"] = (zipfile.ZipInfo("classes.dex"), dex.read("classes.dex"))
        if (source / "native").is_dir():
            library = work / f"lib{name}.so"
            compile_c(java, source / "native", library)
            packed = zipfile.ZipInfo(f"lib/x86_64/{library.name}")
            found[packed.filename] = (packed, library.read_bytes())
        # Code for ARM64 comes from `tools/kd translator`, which has a compiler for it. Without it the app is
        # packed all the same, and its test is left out.
        if (source / "arm64").is_dir() and (ARM64 / f"lib{name}.so").is_file():
            packed = zipfile.ZipInfo(f"lib/arm64-v8a/lib{name}.so")
            found[packed.filename] = (packed, (ARM64 / f"lib{name}.so").read_bytes())
        return found


def build(
    name: str,
    into: Path,
    manifest: Callable[[bytes], bytes] | None = None,
    version: int = 1,
    key: Path | None = None,
    more: dict[str, bytes] | None = None,
    signed_name: str | None = None,
    sign_it: bool = True,
) -> Path:
    """The app of tests/apps/`name` as `into`/`name`.apk.

    `manifest` may change the compiled manifest before the app is signed: that is how a test gets a package
    that aapt2 would refuse to make. `key` is a keystore from `new_key` for packages of one signer; without
    it each package has a key of its own. `more` adds entries.
    """
    java = runtime_build()
    parts = compiled(name, version)
    into.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        whole = work / "whole.apk"
        with zipfile.ZipFile(whole, "w") as apk:
            for entry, data in parts.values():
                changes = manifest and entry.filename == "AndroidManifest.xml"
                entry = copy.copy(entry)
                if entry.filename.endswith(".so"):
                    # Android's own field for this: what to align to, then room. The signer reads it.
                    begin = apk.fp.tell() + 30 + len(entry.filename.encode()) + 6
                    room = -begin % PAGE
                    entry.extra = struct.pack("<HHH", 0xD935, room + 2, PAGE) + bytes(room)
                apk.writestr(entry, manifest(data) if changes else data)
            for extra, data in (more or {}).items():
                apk.writestr(extra, data)
        signed = into / f"{signed_name or name}.apk"
        signed.unlink(missing_ok=True)
        if sign_it:
            sign(java, work, whole, signed, key)
        else:
            shutil.copy(whole, signed)
    # Read-only, as a phone shows an app its package: Android loads no class from a file it can write (T61).
    signed.chmod(0o444)
    return signed


PASSWORD = secrets.token_hex(16)


def _renamed(package: str, other: str) -> Callable[[bytes], bytes]:
    """The compiled manifest with another package of the same length. Its classes are named in full."""

    def entry(name: str) -> bytes:
        return len(name).to_bytes(2, "little") + name.encode("utf-16-le") + bytes(2)

    def change(manifest: bytes) -> bytes:
        assert len(package) == len(other) and manifest.count(entry(package)) == 1, "no one name to change"
        return manifest.replace(entry(package), entry(other))

    return change


def new_key(keys: Path, who: str = "kite-droid test") -> Path:
    """A throwaway key in `keys`, for as long as the tests that made it run."""
    keytool = [
        "keytool",
        "-genkeypair",
        "-keystore",
        str(keys),
        "-storetype",
        "PKCS12",
        "-storepass",
        PASSWORD,
        "-alias",
        "test",
        "-keyalg",
        "EC",
        "-groupname",
        "secp256r1",
        "-validity",
        "3650",
        "-dname",
        f"CN={who}",
    ]
    # It tells of every key it makes: only its complaints are of interest.
    made = subprocess.run(keytool, capture_output=True, text=True, check=False)
    if made.returncode:
        raise runtime_build().Problem(f"keytool made no key: {made.stdout}{made.stderr}")
    return keys


def sign(java, work: Path, unsigned: Path, signed: Path, key: Path | None = None) -> None:
    """With a key that lives as long as this build, unless one is given."""
    keys = key or new_key(work / "key.p12")
    classes = work / "sign"
    javac = ["javac", "-Xlint:all", "-Werror", "-d", str(classes), "-classpath", str(APKSIG)]
    java.run(*javac, str(APPS / "Sign.java"))
    partial = signed.with_suffix(".partial")
    classpath = f"{APKSIG}:{classes}"
    java.run("java", "-classpath", classpath, "Sign", str(keys), PASSWORD, str(unsigned), str(partial))
    shutil.move(partial, signed)


def build_split(split: str, package: str, into: Path, key: Path, version: int = 1) -> Path:
    """A split with a manifest and nothing else, as a density or language split of a bundle may be."""
    java = runtime_build()
    into.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        aapt2 = work / "aapt2"
        with zipfile.ZipFile(AAPT2) as tools:
            aapt2.write_bytes(tools.read("aapt2"))
        aapt2.chmod(0o755)
        manifest = work / "AndroidManifest.xml"
        manifest.write_text(
            '<manifest xmlns:android="http://schemas.android.com/apk/res/android"'
            f' package="{package}" split="{split}" android:versionCode="{version}">'
            '<uses-sdk android:minSdkVersion="37" android:targetSdkVersion="37"/>'
            '<application android:hasCode="false"/></manifest>'
        )
        linked = work / "linked.apk"
        link = [str(aapt2), "link", "-I", str(java.ANDROID), "--manifest", str(manifest)]
        java.run(*link, "-o", str(linked))
        signed = into / f"{split}.apk"
        signed.unlink(missing_ok=True)
        sign(java, work, linked, signed, key)
    return signed


def main(words: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--into", type=Path, default=ROOT / "build/tests")
    arguments = parser.parse_args(words)
    java = runtime_build()
    try:
        for source in sorted(path.parent for path in APPS.glob("*/AndroidManifest.xml")):
            apk = build(source.name, arguments.into)
            print(f"build: test app {apk.name}, {apk.stat().st_size} bytes", flush=True)
        # Five apps of one source, for the one wake-up of many (tests/desk/test_alarm.py).
        for number in range(1, 6):
            change = _renamed("org.kitedroid.clock", f"org.kitedroid.cloc{number}")
            build("clock", arguments.into, change, signed_name=f"clock{number}")
    except (java.Problem, OSError) as problem:
        print(f"build: {problem}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
