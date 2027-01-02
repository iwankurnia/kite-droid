"""Builds the translator's package from the sources that fetch.py brought (docs/translator.md).

It runs in the container of `tools/kd translator`, without a network. The result is build/translator: what an
app's box gets as /data/translator.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SOURCES = ROOT / "cache/translator/src"
OUT = ROOT / "cache/translator/out"
PACKAGE = ROOT / "build/translator"
ANDROID = ROOT / "cache/android"
TEST_APP = ROOT / "tests/apps/arm/arm64/arm.c"
TEST_LIBRARY = ROOT / "build/arm64/libarm.so"
# The licences that go with the package: the name there, and the file of the sources.
LICENCES = {
    "teto-NOTICE": "teto/NOTICE",
    "teto-LICENSE": "teto/LICENSE",
    "bionic-NOTICE": "bionic/libc/NOTICE",
    "icu-LICENSE": "external/icu/LICENSE",
    "llvm-NOTICE": "prebuilts/clang/host/linux-x86/clang-r596125/NOTICE",
    "zlib-LICENSE": "external/zlib/LICENSE",
    "fmtlib-LICENSE": "external/fmtlib/LICENSE",
    "arm-optimized-routines-LICENSE": "external/arm-optimized-routines/LICENSE",
}


class BuildError(Exception):
    """The package cannot be made; the message says why."""


def tool(name: str) -> str:
    settings = tomllib.loads((HERE / "package.toml").read_text(encoding="utf-8"))
    return str(SOURCES / settings["compiler"] / "bin" / name)


def run(*words: str, where: Path = ROOT) -> str:
    done = subprocess.run(words, cwd=where, stdout=subprocess.PIPE, text=True, check=False)
    if done.returncode:
        raise BuildError(f"{Path(words[0]).name} failed with {done.returncode}; its messages are above")
    return done.stdout


def compile_all(jobs: str) -> None:
    # The sources refer to our own modules by their place among them.
    ours = SOURCES / "ours"
    shutil.rmtree(ours, ignore_errors=True)
    shutil.copytree(HERE / "ours", ours)
    print(run(sys.executable, str(HERE / "generate.py"), str(SOURCES), "../out").strip(), flush=True)
    done = subprocess.run(["ninja", "-f", "../out/build.ninja", "-j", jobs], cwd=SOURCES, check=False)
    if done.returncode:
        raise BuildError("the compiler's messages are above")


def lay_out(into: Path) -> list[Path]:
    """The package's files in `into`, without what only a debugger needs."""
    made = []
    for line in (OUT / "package.txt").read_text(encoding="utf-8").splitlines():
        source, place = line.split("\t")
        target = into / place
        target.parent.mkdir(parents=True, exist_ok=True)
        run(tool("llvm-strip"), "--strip-unneeded", "-o", str(target), str(SOURCES / source))
        target.chmod(0o755 if place.startswith("bin/") else 0o644)
        made.append(target)
    (into / "etc").mkdir()
    shutil.copy(HERE / "etc/ld.config.arm64.txt", into / "etc")
    (into / "licences").mkdir()
    for name, source in LICENCES.items():
        shutil.copyfile(SOURCES / source, into / "licences" / name)
    return made


def names(library: Path, kind: str) -> set[str]:
    """The functions a library offers (`defined`) or asks for (`undefined`)."""
    found = set()
    for line in run(tool("llvm-nm"), "-D", "-P", f"--{kind}-only", str(library)).splitlines():
        name, what = line.split()[:2]
        # A weak one may be missing: the code that asks for it looks first.
        if kind == "defined" or what not in "wv":
            found.add(name.split("@")[0])
    return found


def needed(library: Path) -> list[str]:
    return re.findall(r"\(NEEDED\).*\[(.+)\]", run(tool("llvm-readelf"), "-dW", str(library)))


def machine(library: Path) -> str:
    return re.search(r"Machine:\s+(.+)", run(tool("llvm-readelf"), "-hW", str(library))).group(1)


def missing(made: list[Path], android: dict[str, Path]) -> list[str]:
    """What a file of the package asks for and would not find.

    The x86-64 side was linked against empty libraries: building it took none of Google's files.
    Here it is held against the Android that it will run with. The ARM64 side has to be complete in itself.
    """
    own = {
        "lib64": {path.name: path for path in made if path.parent.name == "lib64"},
        "arm64": {path.name: path for path in made if path.parent.name == "arm64"},
    }
    problems, offers = [], {}
    for path in made:
        x86 = path.parent.name == "lib64"
        if ("X86-64" in machine(path)) is not x86:
            problems.append(f"{path.name} is for the wrong processor: {machine(path)}")
        around = {**android, **own["lib64"]} if x86 else own["arm64"]
        seen: list[str] = []
        waiting = needed(path)
        while waiting:
            name = waiting.pop()
            if name in seen:
                continue
            seen.append(name)
            if name not in around:
                problems.append(f"{path.name} needs {name}, which is not there")
                continue
            waiting += needed(around[name])
        offered: set[str] = set()
        for name in seen:
            if name in around:
                place = around[name]
                if place not in offers:
                    offers[place] = names(place, "defined")
                offered |= offers[place]
        absent = names(path, "undefined") - offered
        problems += [f"{path.name} asks for {name}, which nothing offers" for name in sorted(absent)]
    return problems


def android_libraries() -> dict[str, Path]:
    found: dict[str, Path] = {}
    for folder in ("apex/*/lib64", "apex/*/lib64/bionic", "system/lib64"):
        for path in sorted(ANDROID.glob(f"{folder}/*.so")):
            if path.is_file():
                found.setdefault(path.name, path)
    if "libc.so" not in found:
        raise BuildError("Android is not there to check against: run tools/kd fetch")
    return found


def compile_test() -> None:
    """The native code of tests/apps/arm, linked against the package's own libraries."""
    TEST_LIBRARY.parent.mkdir(parents=True, exist_ok=True)
    flags = [
        "--target=aarch64-linux-android37",
        "-std=c11",
        "-O2",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-fPIC",
        "-shared",
    ]
    headers = ["-nostdlibinc", "-isystem", str(SOURCES / "bionic/libc/include")]
    for folder in ("uapi", "uapi/asm-arm64", "android/uapi"):
        headers += ["-isystem", str(SOURCES / "bionic/libc/kernel" / folder)]
    headers += ["-isystem", str(SOURCES / "libnativehelper/include_jni")]
    link = ["-nostdlib", "-fuse-ld=lld", "-Wl,-z,max-page-size=16384,--no-undefined,-soname,libarm.so"]
    libc = str(PACKAGE / "lib64/arm64/libc.so")
    run(tool("clang"), *flags, *headers, *link, str(TEST_APP), libc, "-o", str(TEST_LIBRARY))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", default="4", help="how many files to compile at once")
    arguments = parser.parse_args()
    fresh = PACKAGE.with_name("translator.new")
    try:
        compile_all(arguments.jobs)
        shutil.rmtree(fresh, ignore_errors=True)
        made = lay_out(fresh)
        problems = missing(made, android_libraries())
        if problems:
            raise BuildError("the package is not complete:\n  " + "\n  ".join(problems))
        shutil.rmtree(PACKAGE, ignore_errors=True)
        fresh.rename(PACKAGE)
        compile_test()
    except BuildError as error:
        print(f"translator: {error}", file=sys.stderr)
        return 1
    size = sum(path.stat().st_size for path in PACKAGE.rglob("*") if path.is_file())
    print(
        f"translator: {len(made)} libraries and programs, {size / 1e6:.1f} MB, in {PACKAGE.relative_to(ROOT)}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
