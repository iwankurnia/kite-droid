#!/usr/bin/env python3
"""Compiles our Java against Android 17's real classes and turns it into dex. `tools/kd build` runs it."""

import argparse
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ROOT / "runtime/java"
TARGETS = SOURCES / "nativecalls/targets.txt"
# Classes of the image that Android's jar lacks, to compile against and nothing else.
STUBS = ROOT / "runtime/stubs"
# Both come from `tools/kd fetch` (platform/pins.toml).
ANDROID = ROOT / "cache/downloads/android-classes.jar"
R8 = ROOT / "cache/downloads/r8.jar"
# Android 17: what runs our dex is always that, so D8 rewrites nothing for an older one.
MIN_API = "37"


class Problem(Exception):
    """Something the person can act on."""


def run(*command: str) -> None:
    """The tool's own messages go straight to the screen."""
    if subprocess.run(command, check=False).returncode:
        raise Problem(f"{Path(command[0]).name} failed; its messages are above")


def compile_java(
    sources: list[Path], classes: Path, beside: tuple[Path, ...] = (), lint: str = "all"
) -> None:
    """`android.*` comes from Android's jar (and `beside`, what it lacks), `java.*` from the JDK, so that our
    code stays Java 17."""
    run(
        "javac",
        "--release",
        "17",
        "-proc:none",
        "-encoding",
        "utf-8",
        f"-Xlint:{lint}",
        "-Werror",
        "-classpath",
        ":".join(map(str, [ANDROID, *beside])),
        "-d",
        str(classes),
        *map(str, sources),
    )


def dex(classes: Path, out: Path) -> None:
    """A jar holding `classes.dex`."""
    files = sorted(str(path) for path in classes.rglob("*.class"))
    d8 = ("java", "-classpath", str(R8), "com.android.tools.r8.D8")
    run(*d8, "--min-api", MIN_API, "--lib", str(ANDROID), "--output", str(out), *files)
    seal(out)


def seal(jar: Path) -> None:
    """Android loads no class from a file the process may write to (T61). A box shows our jar read-only
    anyway; the tests build it in a folder they can write in."""
    jar.chmod(0o444)


def native_calls():
    """tools/native_calls.py, which makes the table of Android's native methods replaced by ours."""
    spec = importlib.util.spec_from_file_location("kd_native_calls", ROOT / "tools/native_calls.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build(into: Path) -> Path:
    for needed in (ANDROID, R8):
        if not needed.exists():
            raise Problem(f"{needed.name} is not there: run tools/kd fetch first")
    sources = sorted(SOURCES.rglob("*.java"))
    classes = into / "classes"
    # A class whose source is gone must not stay.
    shutil.rmtree(classes, ignore_errors=True)
    classes.mkdir(parents=True)
    # Compiled apart: what is Android's own must not get into our jar.
    stubs = into / "stubs"
    shutil.rmtree(stubs, ignore_errors=True)
    stubs.mkdir()
    compile_java(sorted(STUBS.rglob("*.java")), stubs)
    compile_java(sources, classes, (stubs,))
    # The C table for Android's native methods is made from the classes just compiled, beside the native
    # build (runtime/native/Makefile reads it from $(BUILD)/native_calls.c).
    table = into / "native/native_calls.c"
    generator = native_calls()
    try:
        made, methods, answered = generator.make(ANDROID, classes, TARGETS, table)
    except generator.Problem as problem:
        raise Problem(str(problem)) from None
    jar, partial = into / "kite-droid.jar", into / "kite-droid.partial.jar"
    dex(classes, partial)
    partial.replace(jar)
    print(f"build: {len(sources)} Java files into {jar.name}", flush=True)
    if made:
        print(
            f"build: {answered} of {methods} native methods in {made} classes into {table.name}", flush=True
        )
    return jar


def main(words: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--into", type=Path, default=ROOT / "build")
    arguments = parser.parse_args(words)
    try:
        build(arguments.into)
    except (Problem, OSError) as problem:
        print(f"build: {problem}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
