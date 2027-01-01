"""The person's pictures, videos, music and downloads that one app may see: which folders, and an index of
what is in them.

The index is made when the app first asks and then follows the folders by inotify, in a thread that sleeps
until something changes. An app that never asks costs nothing.
"""

import contextlib
import ctypes
import hashlib
import mimetypes
import os
import select
import stat
import struct
import threading
import traceback
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from . import beneath, mediainfo


@dataclass(frozen=True)
class Kind:
    # The person's folder (daemon.user_folder) and what Android calls it.
    theirs: str
    androids: str
    # The permission that is enough on its own to see it; without one, only the storage ones are.
    permission: str = ""


# By the names of the settings that allow them (settings.py).
KINDS = {
    "pictures": Kind("Pictures", "Pictures", "android.permission.READ_MEDIA_IMAGES"),
    "videos": Kind("Videos", "Movies", "android.permission.READ_MEDIA_VIDEO"),
    "music": Kind("Music", "Music", "android.permission.READ_MEDIA_AUDIO"),
    "documents": Kind("Documents", "Documents"),
    "downloads": Kind("Downloads", "Download"),
}
STORAGE = "android.permission.READ_EXTERNAL_STORAGE"
ALL_FILES = "android.permission.MANAGE_EXTERNAL_STORAGE"


@dataclass(frozen=True)
class Shown:
    """A folder the app sees: where it is here, and where under Android's shared storage."""

    path: str
    place: str
    write: bool


def unmoved(chosen: str) -> str:
    """A folder the person chose, kept by its real path. Where a link is on the way now, something put it
    there (an app that may write beside it can), and it is not followed: "/" is given to nobody."""
    return chosen if os.path.realpath(chosen) == chosen else "/"


def shared(
    allowed: Mapping[str, bool],
    asked: tuple[str, ...] | None,
    folders: Callable[[str], str],
    off_limits: Callable[[str, bool], bool],
) -> list[Shown]:
    """The person's folders that the app gets: those that the person switched on, for a permission that the
    app asks for in its manifest (None: a test's own app, which counts as asking for the reading ones)."""
    if asked is None:
        asked = (STORAGE,)
    shown = []
    for name, kind in KINDS.items():
        if not allowed.get(name) or not {kind.permission, STORAGE, ALL_FILES} & set(asked):
            continue
        path = os.path.realpath(folders(kind.theirs))
        # Where the desktop has no such folder it says the home folder, which `off_limits` refuses.
        if os.path.isdir(path) and not off_limits(path, True):
            shown.append(Shown(path, kind.androids, ALL_FILES in asked))
    return shown


# --- the index ---

FILES_AT_MOST = 100_000
FOLDERS_AT_MOST = 5_000
DEPTH_AT_MOST = 16
# After a change, how long further ones are waited for before the folder is read again.
SETTLE_SECONDS = 0.2

_CLOSE_WRITE, _MOVED_FROM, _MOVED_TO, _CREATE, _DELETE = 0x8, 0x40, 0x80, 0x100, 0x200
_DELETE_SELF, _MOVE_SELF, _OVERFLOW, _IGNORED, _ONLYDIR = 0x400, 0x800, 0x4000, 0x8000, 0x1000000
_WATCHED = _CLOSE_WRITE | _MOVED_FROM | _MOVED_TO | _CREATE | _DELETE | _DELETE_SELF | _MOVE_SELF | _ONLYDIR
_libc = ctypes.CDLL(None, use_errno=True)


def number(root: str, rel: str) -> int:
    """A file's number for as long as it keeps its place. MediaShelf.java makes the same one."""
    return int.from_bytes(hashlib.sha256(f"{root}\0{rel}".encode()).digest()[:6], "big")


def place(root: str, path: str) -> str:
    """Where under Android's shared storage the app knows a root of the index."""
    if not root.startswith("own."):
        return root
    androids = {kind.theirs: kind.androids for kind in KINDS.values()}
    return f"{androids[root[4:]]}/{os.path.basename(path)}"


def _media(mime: str) -> bool:
    return mime.startswith(("image/", "video/", "audio/"))


class Index:
    """`roots` are what is looked into, by the name the app is told: a folder of Android's such as "Music",
    or "own.Pictures" for the app's own. `changed` is called from the index's thread."""

    def __init__(self, roots: Mapping[str, str], changed: Callable[[], None]) -> None:
        self.roots = dict(roots)
        self.changed = changed
        # Guards rows, roots, waiting and ready.
        self.lock = threading.Lock()
        # (root, folder inside it) -> name -> row. Only the thread writes.
        self.rows: dict[tuple[str, str], dict[str, dict]] = {}
        self.ready = False
        # Whether somebody was answered before the folders were all read, and so must be told when they are.
        self.partial = False
        # The rows in order, until one changes: sorting anew for each page of a large folder would be slow.
        self.sorted: list[dict] | None = None
        self.waiting: list[Callable[[], None]] = []
        self.thread: threading.Thread | None = None
        self.ended = False
        self.added: list[str] = []
        self.wake: tuple[int, int] = (-1, -1)
        self.watches: dict[int, tuple[str, str]] = {}

    def start(self, ready: Callable[[], None]) -> bool:
        """Whether the index is read already. If not, `ready` is called, from the thread, when it is."""
        with self.lock:
            if self.ready or self.ended:
                return True
            self.waiting.append(ready)
            if not self.thread:
                self.wake = os.pipe()
                self.thread = threading.Thread(target=self._run, name="media", daemon=True)
                self.thread.start()
        return False

    def add(self, root: str, path: str) -> None:
        """A folder of the app's own that was made while the app runs."""
        with self.lock:
            if self.ended or self.roots.get(root) == path:
                return
            self.roots[root] = path
            self.added.append(root)
            if self.thread:
                os.write(self.wake[1], b"+")

    def end(self) -> None:
        with self.lock:
            if self.thread and not self.ended:
                os.write(self.wake[1], b".")
            self.ended = True

    def all(self) -> list[dict]:
        with self.lock:
            if not self.ready:
                self.partial = True
            if self.sorted is None:
                found = [row for folder in self.rows.values() for row in folder.values()]
                self.sorted = sorted(found, key=lambda row: row["id"])
            return self.sorted

    # --- the thread ---

    def _run(self) -> None:
        notify = _libc.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK)
        try:
            # Own folders first: a shared one that holds one of them leaves it to them.
            for root in sorted(self.roots, key=lambda root: not root.startswith("own.")):
                self._read(notify, root, "")
            self._done()
            self._follow(notify)
        except Exception:  # noqa: BLE001 - the app must still hear an answer
            traceback.print_exc()
            self._done()
        finally:
            # Under the lock, so that nobody writes to a number that has become another file's.
            with self.lock:
                self.ended = True
                for handle in (notify, *self.wake):
                    if handle >= 0:
                        os.close(handle)

    def _done(self) -> None:
        with self.lock:
            self.ready, waiting, self.waiting = True, self.waiting, []
            partial, self.partial = self.partial, False
        for ready in waiting:
            ready()
        if partial:
            self.changed()

    def _follow(self, notify: int) -> None:
        dirty: set[tuple[str, str]] = set()
        while True:
            # With nothing to do, no time limit: it sleeps until the kernel has something.
            heard = select.select([notify, self.wake[0]], [], [], SETTLE_SECONDS if dirty else None)[0]
            if self.wake[0] in heard:
                if b"." in os.read(self.wake[0], 64):
                    return
                with self.lock:
                    added, self.added = self.added, []
                dirty.update((root, "") for root in added)
                # What held it as part of a shared folder gives it up.
                dirty.update(key for key in self.rows if not key[0].startswith("own."))
            if notify in heard:
                self._events(notify, dirty)
            if not heard and dirty:
                changed = False
                for root, rel in sorted(dirty, key=lambda key: not key[0].startswith("own.")):
                    changed |= self._read(notify, root, rel)
                dirty.clear()
                if changed:
                    self.changed()

    def _events(self, notify: int, dirty: set) -> None:
        raw = os.read(notify, 65536)
        place = 0
        while place < len(raw):
            watch, mask, _, length = struct.unpack_from("iIII", raw, place)
            place += 16 + length
            if mask & _OVERFLOW:
                dirty.update(self.rows)
            if folder := self.watches.get(watch):
                dirty.add(folder)
                if mask & _IGNORED:
                    del self.watches[watch]

    def _forget(self, root: str, rel: str) -> bool:
        with self.lock:
            self.sorted = None
            gone = [
                key
                for key in self.rows
                if key[0] == root and (not rel or key[1] == rel or key[1].startswith(f"{rel}/"))
            ]
            popped = [self.rows.pop(key) for key in gone]
            return any(popped)

    def _read(self, notify: int, root: str, rel: str) -> bool:
        """One folder again, and those below it that are new. Whether anything of it changed."""
        path = self.roots[root]
        # A folder of the app's own inside a shared one is the own root's alone.
        inside = os.path.join(path, rel) if rel else path
        if any(one == inside for name, one in self.roots.items() if name.startswith("own.") and name != root):
            return self._forget(root, rel)
        try:
            top = beneath.exactly(path, os.O_PATH | os.O_DIRECTORY)
            try:
                folder = beneath.below(top, rel, os.O_RDONLY | os.O_DIRECTORY)
            finally:
                os.close(top)
        except OSError:
            return self._forget(root, rel)
        try:
            # By the open folder, so that a link put on the way in the meantime is not followed.
            watch = -1
            if len(self.watches) < FOLDERS_AT_MOST:
                watch = _libc.inotify_add_watch(notify, f"/proc/self/fd/{folder}".encode(), _WATCHED)
            if watch >= 0:
                self.watches[watch] = (root, rel)
            with os.scandir(folder) as entries:
                found = list(entries)
            if any(entry.name == ".nomedia" for entry in found) and root != "Download":
                return self._forget(root, rel)
            return self._take(notify, folder, root, rel, found)
        except OSError:
            return self._forget(root, rel)
        finally:
            os.close(folder)

    def _take(self, notify: int, folder: int, root: str, rel: str, found: list[os.DirEntry]) -> bool:
        before = self.rows.get((root, rel), {})
        room = FILES_AT_MOST - sum(len(rows) for rows in self.rows.values()) + len(before)
        now: dict[str, dict] = {}
        below: list[str] = []
        for entry in found:
            name = entry.name
            # Hidden ones are not media, and a link is not followed: it may lead anywhere.
            if name.startswith(".") or entry.is_symlink() or not _utf8(name):
                continue
            inside = f"{rel}/{name}" if rel else name
            if entry.is_dir(follow_symlinks=False):
                below.append(inside)
                continue
            mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
            wanted = _media(mime) or root in ("Download", "own.Downloads")
            if wanted and len(now) < room and (row := self._row(folder, root, rel, name, mime, before)):
                now[name] = row
        with self.lock:
            self.rows[(root, rel)] = now
            self.sorted = None
        changed = now != before
        known = {key[1] for key in self.rows if key[0] == root and key[1].rpartition("/")[0] == rel}
        for inside in below:
            if inside not in known and inside.count("/") < DEPTH_AT_MOST:
                changed |= self._read(notify, root, inside)
        for inside in known - set(below) - {rel, ""}:
            changed |= self._forget(root, inside)
        return changed

    def _row(self, folder: int, root: str, rel: str, name: str, mime: str, before: dict) -> dict | None:
        try:
            status = os.stat(name, dir_fd=folder, follow_symlinks=False)
            if not stat.S_ISREG(status.st_mode):
                return None
            old = before.get(name)
            time = status.st_mtime_ns // 1_000_000
            if old and (old["size"], old["time"]) == (status.st_size, time):
                return old
            inside = f"{rel}/{name}" if rel else name
            row = {"id": number(root, inside), "root": root, "rel": inside, "name": name, "mime": mime}
            row |= {"size": status.st_size, "time": time}
            row["at"] = f"{place(root, self.roots[root])}/{inside}"
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC
            handle = os.open(name, flags, dir_fd=folder)
            try:
                if stat.S_ISREG(os.fstat(handle).st_mode):
                    row |= mediainfo.of(handle, mime)
            finally:
                os.close(handle)
            return row
        except OSError:
            return None


def _utf8(name: str) -> bool:
    with contextlib.suppress(UnicodeEncodeError):
        name.encode()
        return True
    return False
