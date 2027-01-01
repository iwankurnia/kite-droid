"""Deleting, by an open folder and a name: to the wastebasket (the XDG trash rules) for what lies in the
person's own folders, for good elsewhere."""

import errno
import os
import shutil
import stat
import time
from pathlib import Path
from urllib.parse import quote

TRIES = 1000


def _inside(path: str, folders: list[str]) -> bool:
    return any(path == one or path.startswith(one + os.sep) for one in folders)


def _remove(folder: int, name: str) -> None:
    if stat.S_ISDIR(os.stat(name, dir_fd=folder, follow_symlinks=False).st_mode):
        shutil.rmtree(name, dir_fd=folder)  # follows no link
    else:
        os.unlink(name, dir_fd=folder)


def _mount_top(path: str, device: int) -> str:
    while path != os.sep and os.stat(os.path.dirname(path)).st_dev == device:
        path = os.path.dirname(path)
    return path


def _open_made(name: str, inside: int | None = None) -> int:
    try:
        os.mkdir(name, 0o700, dir_fd=inside)
    except FileExistsError:
        pass
    return os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=inside)


class Wastebasket:
    def __init__(self, data_home: Path, own: list[str]) -> None:
        """`own` are the person's folders. `data_home` is where the home's wastebasket lies."""
        self.home_trash = data_home / "Trash"
        self.own = [os.path.realpath(one) for one in own]

    def delete(self, folder: int, name: str) -> None:
        where = os.readlink(f"/proc/self/fd/{folder}")
        path = os.path.join(where, name)
        parts = Path(path).parts
        trashed = _inside(path, [os.path.realpath(self.home_trash)]) or any(
            part in (".Trash", f".Trash-{os.getuid()}") for part in parts
        )
        if trashed or not _inside(where, self.own):
            _remove(folder, name)
            return
        device = os.fstat(folder).st_dev
        self.home_trash.parent.mkdir(parents=True, exist_ok=True)
        top = None
        if os.stat(self.home_trash.parent).st_dev != device:
            # Another disk, or a btrfs subvolume: it has a wastebasket of its own at its top.
            top = _mount_top(where, device)
        basket = os.path.join(top, f".Trash-{os.getuid()}") if top else str(self.home_trash)
        held = [_open_made(basket)]
        try:
            held.append(_open_made("files", held[0]))
            held.append(_open_made("info", held[0]))
            self._move(folder, name, os.path.relpath(path, top) if top else path, held[1], held[2])
        finally:
            for one in held:
                os.close(one)

    def _move(self, folder: int, name: str, path: str, files: int, info: int) -> None:
        about = f"[Trash Info]\nPath={quote(os.fsencode(path))}\nDeletionDate={time.strftime('%FT%T')}\n"
        for number in range(1, TRIES):
            # Short enough for ".trashinfo" to fit behind it.
            new = os.fsdecode(os.fsencode(name)[:200]) + (f".{number}" if number > 1 else "")
            try:
                note = os.open(f"{new}.trashinfo", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=info)
            except FileExistsError:
                continue
            with os.fdopen(note, "w") as file:
                file.write(about)
            try:
                os.stat(new, dir_fd=files, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                os.unlink(f"{new}.trashinfo", dir_fd=info)
                continue
            try:
                os.rename(name, new, src_dir_fd=folder, dst_dir_fd=files)
            except OSError:
                os.unlink(f"{new}.trashinfo", dir_fd=info)
                raise
            return
        raise OSError(errno.EEXIST, "too many files of this name in the wastebasket")
