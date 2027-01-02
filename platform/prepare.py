#!/usr/bin/env python3
"""Makes what Android's runtime needs beside its own files: the property file, the linker configuration and
a boot image of our own. It goes into cache/prepared/<hash of everything it was made from>/ and is made once.

Run inside a container that has Android's folders at /system and /apex and nothing else at /linkerconfig
(`tools/kd` does). Everything written here is made from Google's files: it stays in cache/, never in the
repository or a release.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PLATFORM = Path(__file__).resolve().parent
ROOT = PLATFORM.parent
# Where the boot image lies inside, and where Android's own tool writes the linker configuration.
BOOT = Path("/data/boot")
LINKERCONFIG = Path("/linkerconfig")
# What decides what is made: change one and it is made anew.
SOURCES = ("prepare.py", "props.py", "props.toml", "bootclasspath.py", "files.toml", "symbols.py")
# Android's libraries, for its tools while no linker configuration exists yet.
LIBRARIES = "/apex/com.android.runtime/lib64/bionic:/apex/com.android.art/lib64:/system/lib64"
ENVIRONMENT = {
    "ANDROID_ROOT": "/system",
    "ANDROID_DATA": "/data",
    "ANDROID_ART_ROOT": "/apex/com.android.art",
    "ANDROID_I18N_ROOT": "/apex/com.android.i18n",
    "ANDROID_TZDATA_ROOT": "/apex/com.android.tzdata",
}
PROFILES = ("/apex/com.android.art/etc/boot-image.prof", "/system/etc/boot-image.prof")


def android(root: Path = ROOT) -> Path:
    return root / "cache/android"


def folder(root: Path = ROOT) -> Path:
    """Where what belongs to the Android now unpacked, and to these scripts, lies."""
    manifest = android(root) / "manifest.json"
    if not manifest.is_file():
        raise Problem("Android's files are not here: run tools/kd fetch")
    digest = hashlib.sha256()
    # The checksum of every unpacked file, not when or from what they were unpacked.
    digest.update(json.dumps(json.loads(manifest.read_text())["files"], sort_keys=True).encode())
    for name in SOURCES:
        digest.update((root / "platform" / name).read_bytes())
    return root / "cache/prepared" / digest.hexdigest()[:16]


class Problem(Exception):
    """Something the person can act on."""


def run(command: list[str], **more: object) -> None:
    done = subprocess.run(command, capture_output=True, text=True, errors="replace", check=False, **more)
    if done.returncode:
        said = (done.stdout + done.stderr).strip()
        raise Problem(f"{Path(command[0]).name} ended with {done.returncode}:\n{said}")


def link_configuration(into: Path) -> None:
    """With Android's own tool (T2), from the list of modules that `kd fetch` wrote as apexd would."""
    command = ["/apex/com.android.runtime/bin/linkerconfig", "--target", str(LINKERCONFIG)]
    run(command, env={**os.environ, **ENVIRONMENT, "LD_LIBRARY_PATH": LIBRARIES})
    shutil.copytree(LINKERCONFIG, into)
    into.chmod(0o755)  # the mount it was copied from is open to all


def boot_image_command(jars: list[str], into: Path) -> list[str]:
    """Android's compiler, with Android's two profiles, for the concurrent-copying collector (T3)."""
    names = ":".join(jars)
    command = ["/apex/com.android.art/bin/dex2oat64"]
    for option in ("-Xms64m", "-Xmx900m", "-Xgc:CC", f"-Xbootclasspath:{names}"):
        command += ["--runtime-arg", option]
    command += ["--runtime-arg", f"-Xbootclasspath-locations:{names}"]
    for jar in jars:
        command += [f"--dex-file={jar}", f"--dex-location={jar}"]
    command += [f"--profile-file={profile}" for profile in PROFILES]
    return command + [
        "--compiler-filter=speed-profile",
        "--instruction-set=x86_64",
        "--instruction-set-features=default",
        "--base=0x70000000",
        f"--image={into / 'x86_64/boot.art'}",
        f"--oat-file={into / 'x86_64/boot.oat'}",
        f"--oat-location={BOOT / 'boot.oat'}",
        "--android-root=/system",
        "--image-format=uncompressed",
        "--avoid-storing-invocation",
        "--no-generate-debug-info",
        "--strip",
        f"-j{min(os.cpu_count() or 1, 4)}",
    ]


def make(into: Path, root: Path = ROOT) -> None:
    """Fills `into`, an empty folder."""
    # Imported here: `tools/kd` loads this file on the computer only to ask where things lie.
    import bootclasspath
    import logd
    import props
    import symbols

    files = android(root)
    (into / "boot/x86_64").mkdir(parents=True)
    try:
        settings = props.properties(files)
        boot, image = bootclasspath.classpaths(files, int(settings["ro.build.version.sdk"]))
        props.write(into / "properties", props.area(settings))
    except (props.Problem, bootclasspath.Problem) as problem:
        raise Problem(str(problem)) from None
    exports = {"BOOTCLASSPATH": ":".join(boot), "DEX2OATBOOTCLASSPATH": ":".join(image)}
    try:
        exports["KD_HWUI"] = symbols.setting(files)
    except symbols.Problem as problem:
        raise Problem(str(problem)) from None
    lines = "".join(f"{name}={value}\n" for name, value in exports.items())
    (into / "environment").write_text(lines, encoding="utf-8")
    link_configuration(into / "linkerconfig")

    said: list[str] = []
    listener = logd.Listener(lambda entry: said.append(entry.lines()) if entry.level in "WEF" else None)
    try:
        run(boot_image_command(image, into / "boot"), env={**os.environ, **ENVIRONMENT})
    except Problem as problem:
        listener.close()
        raise Problem(f"the boot image was not made. {problem}\n{''.join(said[-30:])}") from None
    listener.close()
    # An option the compiler does not know ends it at once, with success, and without an image.
    if not (into / "boot/x86_64/boot.art").is_file() or not (into / "boot/x86_64/boot.oat").is_file():
        raise Problem(f"dex2oat64 ended without writing a boot image:\n{''.join(said[-30:])}")


def prepare(root: Path = ROOT) -> Path:
    """Makes it if it is not there; all of it or nothing.

    What older inputs made stays where it is (about 40 MB each), until `tools/kd clean`.
    """
    target = folder(root)
    if target.is_dir():
        return target
    started = time.monotonic()
    target.parent.mkdir(parents=True, exist_ok=True)
    # A name of this run's own: nothing that is there already has to be removed first.
    partial = Path(tempfile.mkdtemp(prefix=f"{target.name}.partial-", dir=target.parent))
    try:
        make(partial, root)
        partial.chmod(0o755)
        try:
            partial.rename(target)
        except OSError:
            if not target.is_dir():  # otherwise another run made it meanwhile
                raise
    finally:
        if partial.is_dir():
            shutil.rmtree(partial)  # this run's own, left only when making it failed
    size = sum(path.stat().st_size for path in (target / "boot/x86_64").iterdir())
    seconds = time.monotonic() - started
    print(f"prepare: boot image of {size / 1e6:.0f} MB and settings in {seconds:.1f} s", flush=True)
    return target


def main(words: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.parse_args(words)
    try:
        prepare()
    except (Problem, OSError, KeyError) as problem:
        print(f"prepare: {problem}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
