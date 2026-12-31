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
from collections.abc import Iterator
from pathlib import Path

from .paths import Problem, check_app_id

INCOMING = ".incoming"
STARTED = "started"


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
        step. Removed with all that is left in it. Call with the lock held."""
        folder = self.apps / INCOMING / secrets.token_hex(8)
        folder.mkdir(parents=True, mode=0o700)
        try:
            yield folder
        finally:
            erase(folder)

    def clean(self) -> None:
        """Removes what a killed install or removal left behind. Call with the lock held."""
        if (self.apps / INCOMING).exists():
            erase(self.apps / INCOMING)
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
        """Takes the folder `made` as the app's new version. Call with the lock held."""
        folder = self.folder(app)
        versions = folder / "versions"
        versions.mkdir(parents=True, exist_ok=True, mode=0o700)
        name = secrets.token_hex(8)
        sync_tree(made)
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

    def started(self, app: str) -> None:
        """The current version has started once: the older one is no longer wanted."""
        with self.locked():
            current = self.current(app)
            if current is None:
                return
            (current / STARTED).touch()
            (self.folder(app) / "previous").unlink(missing_ok=True)
            self.clean()

    def remove(self, app: str) -> None:
        """The app and its data."""
        with self.locked():
            if self.current(app) is None:
                raise self._missing(app)
            trash = self.apps / INCOMING / secrets.token_hex(8)
            trash.parent.mkdir(exist_ok=True, mode=0o700)
            self.folder(app).rename(trash)
            sync(self.apps)
            erase(trash)
            erase(self.apps / INCOMING)


def package_files(version: Path) -> dict[str, Path]:
    """What of a version folder the app's box shows under /data/app/<id> (box.Box.package)."""
    names = [p for p in version.glob("*.apk")]
    names += version.glob("lib/*/*.so")
    names += version.glob("oat/*/*")
    return {str(path.relative_to(version)): path for path in sorted(names)}
