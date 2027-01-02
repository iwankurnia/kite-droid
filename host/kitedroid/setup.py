"""Makes on this computer what Android needs beside its own files: the settings, the linker configuration and
a boot image. Where a package brings them (`android/prepared`), there is nothing to make.

    <data>/android/made/<key>/     what one Android and one version of ours made; never changed
    <data>/android/made/.new-*/    one that is being made; whatever is found of it later is removed

The key is made from what the files depend on, so a change makes them anew beside the old ones, which stay
while an app that runs holds them. One is made at a time, under a lock, checked, and renamed into place: a
kill, a full disk or a cancel leaves the whole one or none.

The processor's features are not part of the key: the image is built for every x86-64 (MEASUREMENTS.md).
"""

import contextlib
import errno
import fcntl
import hashlib
import importlib.util
import json
import os
import secrets
import shutil
import stat
import sys
from collections.abc import Callable
from pathlib import Path

from . import box, toolbox
from .library import erase, sync, sync_tree
from .paths import Paths, Problem

PLATFORM = Path(__file__).resolve().parents[2] / "platform"
# Our own version, as far as what is made depends on it.
SOURCES = ("prepare.py", "props.py", "props.toml", "bootclasspath.py", "symbols.py")
# The app id of the box the tools run in. It is no app's.
PREPARER = "kitedroid.prepare"
LINKERCONFIG = "/apex/com.android.runtime/bin/linkerconfig"
MADE_FILE = "made.json"
# Held by whoever uses a made folder.
HOLD = "hold"
SECONDS = 600
# What the tools may make, far above what they do.
LARGEST = 512 * 1024 * 1024
# About twice what is made: there is a copy while it is being made.
NEEDED = 100 * 1024 * 1024
# The compiler reserves far more than it uses, and without systemd a reservation counts: with the usual 2 GiB
# it tries for ever to get more.
LIMITS = box.Limits(memory=6 * 1024**3)
STEPS = ("Reading Android's settings", "Setting up Android's libraries", "Preparing Android's core")

Progress = Callable[[int, int, str], None]


def _platform(name: str):
    """A module of platform/, by its path (T49)."""
    spec = importlib.util.spec_from_file_location(f"kd_{name}", PLATFORM / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _quiet(step: int, total: int, what: str) -> None:
    pass


class _Inputs:
    """What the made files come from, read once: the settings and class paths of this Android."""

    def __init__(self, android: Path) -> None:
        props, classpath = _platform("props"), _platform("bootclasspath")
        try:
            self.settings = props.properties(android)
            sdk = int(self.settings["ro.build.version.sdk"])
            self.boot, self.image = classpath.classpaths(android, sdk)
            # What an update of Android changes: the build's own words, and its jars and tools.
            sizes = [(one, os.stat(android / one.lstrip("/")).st_size) for one in self.boot]
            tools = [
                os.stat(android / one.lstrip("/")).st_size
                for one in (toolbox.DEX2OAT, LINKERCONFIG, "/system/lib64/libhwui.so")
            ]
        except (props.Problem, classpath.Problem, OSError, KeyError) as problem:
            if not (android / "system").is_dir():
                raise Problem("Android is not here yet: run `kite-droid setup` to fetch it") from None
            raise Problem(f"Android's files in {android} cannot be read: {problem}") from None
        self.area = props.area
        said = json.dumps([self.settings, self.image, sizes, tools], sort_keys=True)
        digest = hashlib.sha256(said.encode())
        for name in SOURCES:
            digest.update((PLATFORM / name).read_bytes())
        self.key = digest.hexdigest()[:16]


def made(where: Paths) -> Path:
    return where.data / "android/made"


def _whole(folder: Path) -> bool:
    """Every file that was made is there with its size."""
    try:
        sizes = json.loads((folder / MADE_FILE).read_text())
        return all(os.lstat(folder / name).st_size == size for name, size in sizes.items())
    except (OSError, ValueError, AttributeError):
        return False


def version(where: Paths) -> str:
    """What `Parts.version` will be, without making anything: apps are prepared for one of these."""
    carried = where.android / "prepared"
    if (carried / "environment").is_file():
        return carried.resolve().name
    return _Inputs(where.android_files).key


def ready(where: Paths) -> toolbox.Parts | None:
    """Android's parts, or None where something has to be made first. Makes nothing."""
    android, files = where.android, where.android_files
    if (android / "prepared/environment").is_file():
        return toolbox.Parts.find(android, files=files)
    folder = made(where) / _Inputs(files).key
    if not _whole(folder):
        return None
    _tidy(folder.parent, folder.name)
    return toolbox.Parts.find(android, folder, files)


def _tidy(folder: Path, current: str) -> None:
    """The old ones may have been let go since they were last looked at. Never waits."""
    if set(os.listdir(folder)) <= {current, "lock"}:
        return
    with contextlib.suppress(OSError), open(folder / "lock", "a") as file:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _clean(folder, current)


def hold(parts: toolbox.Parts) -> int:
    """Keeps the made folder from being removed until the descriptor given back is closed; -1 where nothing
    was made here."""
    file = parts.prepared / HOLD
    try:
        held = os.open(file, os.O_RDONLY | os.O_CLOEXEC)
    except FileNotFoundError:
        if (parts.prepared / "environment").is_file():
            return -1
        raise _replaced() from None
    fcntl.flock(held, fcntl.LOCK_SH)
    # It may have been removed between the look and the lock.
    if not file.exists():
        os.close(held)
        raise _replaced()
    return held


def _replaced() -> Problem:
    return Problem("Android's parts were updated at this moment. Start the app again.")


@contextlib.contextmanager
def _locked(folder: Path, cancel: toolbox.Cancel | None):
    """One at a time: two helpers, or `install` and `run` together."""
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(folder / "lock", "a") as file:
        while True:
            try:
                fcntl.flock(file, fcntl.LOCK_EX | (fcntl.LOCK_NB if cancel else 0))
                break
            except BlockingIOError:
                # Another is at it. Woken by the person's cancel, or looked at again a little later.
                cancel.wait(0.2)
        yield


def _clean(folder: Path, current: str) -> None:
    """Removes what was left half made, and the old ones that nobody holds. Call with the lock held."""
    for one in folder.iterdir():
        if one.name in (current, "lock") or not one.is_dir():
            continue
        try:
            held = os.open(one / HOLD, os.O_RDONLY)
        except OSError:
            erase(one)
            continue
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            erase(one)
        except BlockingIOError:
            pass
        finally:
            os.close(held)


def ensure(
    where: Paths,
    progress: Progress = _quiet,
    cancel: toolbox.Cancel | None = None,
    change=lambda words: words,
) -> toolbox.Parts:
    """Android's parts, made first where they are not there. Cancelled: toolbox.Cancelled, and nothing of it
    stays."""
    android, files = where.android, where.android_files.resolve()
    if (android / "prepared/environment").is_file():
        return toolbox.Parts.find(android, files=files)
    inputs = _Inputs(files)
    folder = made(where)
    target = folder / inputs.key
    try:
        with _locked(folder, cancel):
            _clean(folder, inputs.key)
            if not _whole(target):
                if target.exists():
                    erase(target)
                # Before, because the tools say nothing of a full disk, and remove what they had begun.
                if shutil.disk_usage(folder).free < NEEDED:
                    raise _no_room()
                _make(inputs, (android, files), folder, target, progress, cancel, change)
    except OSError as error:
        if error.errno in (errno.ENOSPC, errno.EDQUOT):
            raise _no_room() from None
        raise Problem(f"Android could not be prepared: {error.strerror or error}") from None
    return toolbox.Parts.find(android, target, files)


def _no_room() -> Problem:
    return Problem("there is not enough room on the disk to prepare Android (it needs about 100 MB)")


def _make(inputs, where: tuple[Path, Path], folder: Path, target: Path, progress, cancel, change) -> None:
    new = folder / f".new-{secrets.token_hex(8)}"
    new.mkdir(mode=0o700)
    try:
        progress(0, len(STEPS), STEPS[0])
        _platform("props").write(new / "properties", inputs.area(inputs.settings))
        exports = {"BOOTCLASSPATH": ":".join(inputs.boot), "DEX2OATBOOTCLASSPATH": ":".join(inputs.image)}
        symbols = _platform("symbols")
        try:
            exports["KD_HWUI"] = symbols.setting(where[1])
        except symbols.Problem as problem:
            raise Problem(str(problem)) from None
        lines = "".join(f"{name}={value}\n" for name, value in exports.items())
        (new / "environment").write_text(lines, encoding="utf-8")
        (new / "linkerconfig").mkdir()
        (new / "boot").mkdir()

        parts = toolbox.Parts.find(where[0], new, where[1])
        prepare = _platform("prepare")

        progress(1, len(STEPS), STEPS[1])
        # Before there is a linker configuration: Android's own libraries, and none of ours.
        first = {"LD_PRELOAD": "", "LD_LIBRARY_PATH": prepare.LIBRARIES}
        words = [LINKERCONFIG, "--target", box.OUTPUT]
        _tool(parts, words, new / "work", first, "linkerconfig", cancel, change)
        _take(new / "work", new / "linkerconfig")

        progress(2, len(STEPS), STEPS[2])
        words = prepare.boot_image_command(inputs.image, Path(box.OUTPUT))
        (new / "work/x86_64").mkdir(parents=True)
        _tool(parts, words, new / "work", {}, "dex2oat", cancel, change)
        _take(new / "work", new / "boot")

        _check(new)
        (new / HOLD).touch(mode=0o600)
        sizes = {
            str(path.relative_to(new)): path.lstat().st_size for path in new.rglob("*") if path.is_file()
        }
        (new / MADE_FILE).write_text(json.dumps(sizes), encoding="utf-8")
        sync_tree(new)
        new.rename(target)
        sync(folder)
    finally:
        if new.exists():
            erase(new)


def _tool(parts, words: list[str], out: Path, settings: dict, name: str, cancel, change) -> None:
    """One of Android's tools, in a box as when installing: no network, and one folder to write."""
    out.mkdir(exist_ok=True)
    with toolbox.scratch(out.parent) as data:
        description = toolbox.described(parts, PREPARER, data, {}, out, settings=settings, limits=LIMITS)
        try:
            code, output = toolbox.run(description, words, SECONDS, change, cancel)
        except toolbox.Cancelled:
            raise
        except Problem:
            raise Problem(f"Android could not be prepared: {name} did not end as it should") from None
    if code:
        tail = output[-600:].decode(errors="replace")
        tail = "".join(c for c in tail if c.isprintable() or c == "\n")
        raise Problem(f"Android could not be prepared ({name} ended with {code}).\n{tail}")


def _take(work: Path, into: Path) -> None:
    """Moves what a box made, where it is only folders and ordinary files of a sensible size. The box is gone,
    so nothing can change it any more."""
    total = 0
    for path in work.rglob("*"):
        about = path.lstat()
        total += about.st_size
        if not (stat.S_ISDIR(about.st_mode) or stat.S_ISREG(about.st_mode)) or total > LARGEST:
            raise Problem("Android could not be prepared: its tools made something they should not have")
    into.rmdir()
    work.rename(into)


def _check(new: Path) -> None:
    def starts(name: str, with_: bytes) -> bool:
        try:
            with (new / name).open("rb") as file:
                return file.read(len(with_)) == with_
        except OSError:
            return False

    wanted = {
        "boot/x86_64/boot.art": b"art\n",
        "boot/x86_64/boot.oat": b"\x7fELF",
        "linkerconfig/ld.config.txt": b"",
    }
    for name, beginning in wanted.items():
        if not starts(name, beginning):
            # A tool can end well and have made nothing.
            raise Problem(f"Android could not be prepared: {name} was not made")
