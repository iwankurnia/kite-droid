"""The installed apps on disk. Each app has a folder of versions; `current` and `previous` are links that are
swapped in one step, so that whenever the program is killed there is either the old app or the new one.

    apps/<id>/versions/<name>/   base.apk, split_1.apk, ..., lib/, oat/, info.json, icon.png, started
    apps/<id>/current            -> versions/<name>
    apps/<id>/previous           -> the last one that started, while the current one has not
    apps/<id>/data/              the app's own files
"""

import contextlib
import fcntl
import json
import os
import secrets
from collections.abc import Callable, Iterator
from pathlib import Path

from .paths import Problem, check_app_id

INCOMING = ".incoming"
STARTED = "started"
RUNNING = "running"


def _open_folder(name: str | Path, inside: int | None = None) -> int | None:
    """Opens a folder, after giving us the rights to it. None for anything else, a link too."""
    try:
        held = os.open(name, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=inside)
    except NotADirectoryError:
        return None
    try:
        # By what is held and not by its name: that may be another thing by now.
        os.chmod(f"/proc/self/fd/{held}", 0o700)
        return os.open(".", os.O_RDONLY | os.O_DIRECTORY, dir_fd=held)
    finally:
        os.close(held)


def _empty(folder: int, into: int) -> None:
    """Removes the files in a folder, and moves the folders in it to another."""
    for name in os.listdir(folder):
        inner = _open_folder(name, folder)
        if inner is None:
            os.unlink(name, dir_fd=folder)
        else:
            os.close(inner)
            os.rename(name, secrets.token_hex(8), src_dir_fd=folder, dst_dir_fd=into)


def erase(folder: Path) -> None:
    """Removes a folder whatever an app did to it, and may still be doing. It never follows a link: every step
    goes by an open folder, not by a path. Folders within folders are brought to the top one by one, as an app
    can make more of them than a path or a recursion can hold."""
    try:
        top = _open_folder(folder)
    except FileNotFoundError:
        return
    if top is None:
        folder.unlink(missing_ok=True)
        return
    try:
        while names := os.listdir(top):
            for name in names:
                inner = _open_folder(name, top)
                if inner is None:
                    os.unlink(name, dir_fd=top)
                    continue
                try:
                    _empty(inner, top)
                finally:
                    os.close(inner)
                os.rmdir(name, dir_fd=top)
    finally:
        os.close(top)
    folder.rmdir()


def _in_use(path: Path, kind: int = os.O_RDONLY | os.O_DIRECTORY) -> bool:
    """Whether somebody else holds a lock on the file or folder."""
    try:
        held = os.open(path, kind | os.O_NOFOLLOW)
    except OSError:
        return False
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    finally:
        os.close(held)
    return False


def sync(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def sync_tree(folder: Path) -> None:
    for root, _, files in os.walk(folder):
        for name in files:
            sync(Path(root, name))
        sync(Path(root))


class StillRunning(Problem):
    """The app has to be ended before this can be done."""


class Library:
    def __init__(self, apps: Path) -> None:
        self.apps = apps

    @contextlib.contextmanager
    def locked(self) -> Iterator[None]:
        """One change at a time."""
        self.apps.mkdir(parents=True, exist_ok=True, mode=0o700)
        with open(self.apps / ".lock", "a") as file:
            fcntl.flock(file, fcntl.LOCK_EX)
            yield

    def folder(self, app: str) -> Path:
        return self.apps / check_app_id(app)

    def current(self, app: str) -> Path | None:
        return self._target(self.folder(app) / "current")

    def _target(self, link: Path) -> Path | None:
        return link.parent / os.readlink(link) if link.is_symlink() else None

    def _missing(self, app: str) -> Problem:
        return Problem(f"{app} is not installed. `kite-droid list` shows what is.")

    def info(self, app: str) -> dict:
        version = self.current(app)
        if version is None:
            raise self._missing(app)
        try:
            return json.loads((version / "info.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise Problem(
                f"What is known of {app} cannot be read. `kite-droid remove {app}` removes it and its data."
            ) from None

    def installed(self) -> list[str]:
        if not self.apps.is_dir():
            return []
        return sorted(p.name for p in self.apps.iterdir() if (p / "current").is_symlink())

    @contextlib.contextmanager
    def incoming(self) -> Iterator[Path]:
        """A scratch folder on the same disk as the apps, so that what is made there can be moved in one
        step. Removed with all that is left in it. It is locked while in use, so `clean` leaves it alone.
        Call without the lock held."""
        folder = self.apps / INCOMING / secrets.token_hex(8)
        with self.locked():
            folder.mkdir(parents=True, mode=0o700)
            held = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
            fcntl.flock(held, fcntl.LOCK_EX)
        try:
            yield folder
        finally:
            # Still locked while it goes, so that nobody else removes it at the same time.
            try:
                erase(folder)
            finally:
                os.close(held)

    def clean(self) -> None:
        """Removes what a killed install or removal left behind. Call with the lock held."""
        if (self.apps / INCOMING).is_dir():
            for folder in (self.apps / INCOMING).iterdir():
                if not _in_use(folder):
                    erase(folder)
            with contextlib.suppress(OSError):
                (self.apps / INCOMING).rmdir()
        for app in self.apps.iterdir():
            if not (app / "versions").is_dir():
                continue
            kept = {self._target(app / "current"), self._target(app / "previous")}
            if self._target(app / "current") is None:
                (app / "previous").unlink(missing_ok=True)
                kept = set()
            for version in (app / "versions").iterdir():
                if version not in kept:
                    erase(version)
            with contextlib.suppress(OSError):
                (app / "versions").rmdir()
                app.rmdir()

    def add(self, app: str, made: Path) -> None:
        """Takes the folder `made` as the app's new version. Call `sync_tree` for it first, and this with the
        lock held."""
        folder = self.folder(app)
        versions = folder / "versions"
        versions.mkdir(parents=True, exist_ok=True, mode=0o700)
        name = secrets.token_hex(8)
        made.rename(versions / name)
        sync(versions)
        current = self.current(app)
        # The one to go back to is the last that started.
        if current and (current / STARTED).exists():
            self._point(folder / "previous", current)
        self._point(folder / "current", versions / name)
        self.clean()

    def _point(self, link: Path, target: Path) -> None:
        temporary = link.with_name(link.name + ".new")
        temporary.unlink(missing_ok=True)
        temporary.symlink_to(os.path.relpath(target, link.parent))
        temporary.replace(link)
        sync(link.parent)

    def hold(self, app: str) -> int:
        """Marks the app as running, until the descriptor given back is closed. Call with the lock held."""
        held = os.open(self.folder(app) / RUNNING, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
        fcntl.flock(held, fcntl.LOCK_SH)
        return held

    def started(self, app: str, version: Path) -> None:
        """`version` has started once: if it is still the current one, the older one is no longer wanted."""
        with self.locked():
            current = self.current(app)
            if current is None or current != version:
                return
            (current / STARTED).touch()
            (self.folder(app) / "previous").unlink(missing_ok=True)
            self.clean()

    def remove(self, app: str, also: Callable[[], None] = lambda: None) -> None:
        """The app and its data. `also` runs under the same lock, so that no install comes in between."""
        with self.locked():
            if self.current(app) is None:
                raise self._missing(app)
            if _in_use(self.folder(app) / RUNNING, os.O_RDONLY):
                raise StillRunning(f"{app} is running. `kite-droid stop {app}` ends it.")
            trash = self.apps / INCOMING / secrets.token_hex(8)
            trash.parent.mkdir(exist_ok=True, mode=0o700)
            self.folder(app).rename(trash)
            sync(self.apps)
            held = os.open(trash, os.O_RDONLY | os.O_DIRECTORY)
            fcntl.flock(held, fcntl.LOCK_EX)
            also()
        # Much data takes long to erase, and the helper with all its windows may be waiting for the lock.
        try:
            erase(trash)
        finally:
            os.close(held)


def package_files(version: Path) -> dict[str, Path]:
    """What of a version folder the app's box shows under /data/app/<id> (box.Box.package)."""
    names = [p for p in version.glob("*.apk")]
    names += version.glob("lib/*/*.so")
    names += version.glob("oat/*/*")
    return {str(path.relative_to(version)): path for path in sorted(names)}
