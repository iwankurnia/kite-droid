"""One app's file requests. A picked file or folder is a random key to the app; a path never goes to it.

Everything is opened through beneath.py, and all checks are made on what is open, never on a name that the
app could have swapped since.

The work is given to `run`, a thread of the app's own (worker.py), as a disk can hang. Only there are `store`
and `picked` touched; `asking` and `closed` belong to the main loop.
"""

import errno
import json
import mimetypes
import os
import secrets
import stat
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from ..messages import FileRequest
from ..paths import Problem
from . import beneath, readonly
from .store import Entry, Made, Store
from .trash import Wastebasket

# The folders every app has without asking: what follows "own." in a key.
OWN = ("Pictures", "Videos", "Music", "Downloads")
# Room for an answer's entries: a line is 64 KiB at most.
ENTRIES_AT_MOST = 60_000
PICKS_AT_ONCE = 64
NAMES_TRIED = 1000
LABEL_AT_MOST = 64

# mode: how it is opened, whether it is emptied, whether it writes
MODES = {
    "r": (os.O_RDONLY, False, False),
    "w": (os.O_WRONLY, True, True),
    "wt": (os.O_WRONLY, True, True),
    "wa": (os.O_WRONLY | os.O_APPEND, False, True),
    "rw": (os.O_RDWR, False, True),
    "rwt": (os.O_RDWR, True, True),
}


@dataclass(frozen=True)
class Pick:
    """A question for the person: `kind` is open, save or folder."""

    kind: str
    many: bool
    mimes: tuple[str, ...]
    name: str


# Shows the desktop's file window. It answers later with each path chosen and whether it may be written,
# nothing where the person cancelled, and gives back what takes the question away again.
Chooser = Callable[[Pick, Callable[[list[tuple[str, bool]]], None]], Callable[[], None]]
Reply = Callable[[dict, int | None], None]
Answer = tuple[dict, int | None]


class Refused(Exception):
    def __init__(self, number: int, why: str) -> None:
        super().__init__(why)
        self.number, self.why = number, why


def _no(number: int) -> Refused:
    return Refused(number, os.strerror(number))


def _plain(name: str) -> str:
    """A name of one file in a folder, and nothing else."""
    if name in ("", ".", "..") or "/" in name or "\0" in name:
        raise Refused(errno.EINVAL, "not a file name")
    return name


def _fits_in_a_line(name: str) -> bool:
    try:
        name.encode()
    except UnicodeEncodeError:
        # Not UTF-8 on the disk: the app could not name it back.
        return False
    return True


def _about(key: str, rel: str, name: str, status: os.stat_result, write: bool) -> dict:
    folder = stat.S_ISDIR(status.st_mode)
    mime = "inode/directory" if folder else mimetypes.guess_type(name)[0] or "application/octet-stream"
    return {
        "key": key,
        "rel": rel,
        "name": name,
        "size": status.st_size,
        "time": status.st_mtime_ns // 1_000_000,
        "dir": folder,
        "mime": mime,
        "write": write,
    }


def _usual(status: os.stat_result) -> bool:
    """A file or a folder: nothing else is ever told of or handed over."""
    return stat.S_ISREG(status.st_mode) or stat.S_ISDIR(status.st_mode)


class AtOnce:
    """Does each job where it is asked for. worker.py has the one that does not hold up its caller."""

    def __call__(self, job: Callable[[], Answer], done: Callable[[Answer], None]) -> bool:
        """Does `job` and gives `done` its result; whether there was room for it."""
        done(job())
        return True

    def end(self) -> None:
        """Nothing that waits is begun any more."""


class Files:
    def __init__(
        self,
        store: Store,
        label: str,
        folders: Callable[[str], str],
        wastebasket: Wastebasket,
        chooser: Chooser | None = None,
        run: AtOnce | None = None,
    ) -> None:
        """`folders` says where the person's folder for one of `OWN` is. `label` names the app's folders in
        them."""
        self.store, self.folders, self.wastebasket, self.chooser = store, folders, wastebasket, chooser
        self.run = run or AtOnce()
        clean = "".join(one for one in label if one.isprintable() and one != "/")
        self.label = clean.strip().lstrip(".").strip()[:LABEL_AT_MOST]
        self.picked: dict[str, Entry] = {}
        # The questions that are open, each with what takes it away.
        self.asking: dict[int, Callable[[], None]] = {}
        self.closed = False

    def close(self) -> None:
        self.closed = True
        self.run.end()
        asking, self.asking = self.asking, {}
        for withdraw in asking.values():
            withdraw()

    def handle(self, request: FileRequest, reply: Reply) -> None:
        if request.do != "pick":
            self._do(request, lambda: self._answered(request), reply)
            return
        try:
            self._pick(request, reply)
        except Refused as error:
            reply(self._refusal(request.id, error), None)

    def _do(self, request: FileRequest, work: Callable[[], Answer], reply: Reply) -> None:
        def job() -> Answer:
            try:
                return work()
            except (Refused, OSError, ValueError, Problem) as error:
                return self._refusal(request.id, error), None

        if not self.run(job, lambda answer: reply(*answer)):
            reply(self._refusal(request.id, _no(errno.EBUSY)), None)

    def _answered(self, request: FileRequest) -> Answer:
        if request.do == "open":
            return {"id": request.id, "ok": True, "file": True}, self._open(request)
        return {"id": request.id, "ok": True, **getattr(self, f"_{request.do}")(request)}, None

    def _refusal(self, number: int, error: Exception) -> dict:
        # Never the text of an OSError: it names paths.
        if isinstance(error, Refused):
            code, why = error.number, error.why
        elif isinstance(error, OSError):
            code = error.errno or errno.EIO
            why = "that leads out of the folder" if code == errno.EXDEV else os.strerror(code)
        elif isinstance(error, Problem):
            code, why = errno.ENOSYS, str(error)
        else:
            code, why = errno.EINVAL, "not a file name"
        return {"id": number, "ok": False, "why": why, "errno": code}

    # --- keys ---

    def _entry(self, key: str, change: bool = False) -> Entry:
        if key.startswith("own.") and key[4:] in OWN:
            return Entry(self._own(key[4:]), True, True)
        entry = self.picked.get(key) or self.store.kept.get(key)
        if not entry:
            raise Refused(errno.EACCES, "nobody picked this")
        if change and not entry.write:
            raise Refused(errno.EROFS, "picked for reading only")
        return entry

    def _own(self, kind: str) -> str:
        """The app's own folder among the person's. Only one that was made for it: a folder of the same name
        that was there before, the person's or another app's, is never given to it."""
        made = self.store.made.get(kind)
        if made:
            try:
                status = os.lstat(made.path)
            except FileNotFoundError:
                pass
            else:
                if (status.st_dev, status.st_ino) == (made.dev, made.ino) and stat.S_ISDIR(status.st_mode):
                    return made.path
        top = os.path.realpath(self.folders(kind))
        os.makedirs(top, exist_ok=True)
        name = self.label or "Android app"
        for number in range(1, NAMES_TRIED):
            path = os.path.join(top, name if number == 1 else f"{name} ({number})")
            try:
                os.mkdir(path, 0o755)
            except FileExistsError:
                continue
            status = os.lstat(path)
            self.store.made[kind] = Made(path, status.st_dev, status.st_ino)
            self.store.save()
            return path
        raise _no(errno.EEXIST)

    # --- what is looked at ---

    @contextmanager
    def _opened(self, entry: Entry, rel: str, flags: int) -> Iterator[int]:
        """`rel` of what the key stands for, open and known to be a file or a folder."""
        # O_NONBLOCK: a pipe with nobody at its other end would hold up every app.
        flags |= os.O_NONBLOCK | os.O_NOCTTY if not flags & os.O_PATH else 0
        if entry.folder:
            top = beneath.exactly(entry.path, os.O_PATH | os.O_DIRECTORY)
            try:
                handle = beneath.below(top, rel, flags)
            finally:
                os.close(top)
        elif rel:
            raise _no(errno.ENOTDIR)
        else:
            handle = beneath.exactly(entry.path, flags)
        try:
            status = os.fstat(handle)
            if not _usual(status):
                raise _no(errno.EACCES)
            yield handle
        finally:
            os.close(handle)

    def _open(self, request: FileRequest) -> int:
        flags, empty, writes = MODES[request.mode]
        entry = self._entry(request.key, change=writes)
        with self._opened(entry, request.rel, flags) as held:
            if not stat.S_ISREG(os.fstat(held).st_mode):
                raise _no(errno.EISDIR)
            if not entry.write:
                return readonly.reopen(held)
            if empty:
                os.ftruncate(held, 0)
            os.set_blocking(held, True)
            return os.dup(held)

    def _one(self, key: str, entry: Entry, rel: str) -> dict:
        with self._opened(entry, rel, os.O_PATH) as held:
            name = rel.rstrip("/").rpartition("/")[2] or os.path.basename(entry.path)
            return _about(key, rel, name, os.fstat(held), entry.write)

    def _about(self, request: FileRequest) -> dict:
        return {"file": self._one(request.key, self._entry(request.key), request.rel)}

    def _list(self, request: FileRequest) -> dict:
        """A folder's files by name, from number `start`; `next` says where to go on where not all fit."""
        entry = self._entry(request.key)
        with self._opened(entry, request.rel, os.O_RDONLY | os.O_DIRECTORY) as folder:
            names = sorted(os.listdir(folder))
        files, room = [], ENTRIES_AT_MOST
        for at in range(request.start, len(names)):
            name = names[at]
            if not _fits_in_a_line(name):
                continue
            rel = f"{request.rel.rstrip('/')}/{name}" if request.rel else name
            try:
                # From the top again, so that a link is judged as it will be when it is opened.
                with self._opened(entry, rel, os.O_PATH) as held:
                    about = _about(request.key, rel, name, os.fstat(held), entry.write)
            except (OSError, Refused):
                continue
            room -= len(json.dumps(about)) + 1
            if room < 0 and files:
                return {"files": files, "next": at}
            files.append(about)
        return {"files": files}

    # --- what is changed ---

    def _make(self, request: FileRequest) -> dict:
        entry = self._entry(request.key, change=True)
        name = _plain(request.name)
        stem, suffix = os.path.splitext(name)
        with self._opened(entry, request.rel, os.O_RDONLY | os.O_DIRECTORY) as folder:
            for number in range(1, NAMES_TRIED):
                new = name if number == 1 else f"{stem} ({number}){suffix}"
                try:
                    if request.folder:
                        os.mkdir(new, 0o755, dir_fd=folder)
                    else:
                        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_CLOEXEC
                        os.close(os.open(new, flags, 0o644, dir_fd=folder))
                    break
                except FileExistsError:
                    continue
            else:
                raise _no(errno.EEXIST)
        rel = f"{request.rel.rstrip('/')}/{new}" if request.rel else new
        return {"file": self._one(request.key, entry, rel)}

    @contextmanager
    def _parent(self, request: FileRequest) -> Iterator[tuple[Entry, str, int, str]]:
        """For what changes a folder's entry: the folder that holds `rel`, open, and the name in it."""
        entry = self._entry(request.key, change=True)
        up, _, name = request.rel.rpartition("/")
        _plain(name)  # so what was picked itself is never renamed or deleted
        with self._opened(entry, up, os.O_RDONLY | os.O_DIRECTORY) as folder:
            yield entry, up, folder, name

    def _rename(self, request: FileRequest) -> dict:
        new = _plain(request.name)
        with self._parent(request) as (entry, up, folder, name):
            beneath.rename_new(folder, name, new)
        return {"file": self._one(request.key, entry, f"{up}/{new}" if up else new)}

    def _delete(self, request: FileRequest) -> dict:
        with self._parent(request) as (_, _, folder, name):
            self.wastebasket.delete(folder, name)
        return {}

    # --- what is remembered ---

    def _keep(self, request: FileRequest) -> dict:
        if request.off:
            self.store.drop(request.key)
        elif not request.key.startswith("own."):
            self.store.keep(request.key, self._entry(request.key))
        else:
            self._entry(request.key)
        return {}

    def _kept(self, request: FileRequest) -> dict:
        return {"keys": list(self.store.kept)}

    # --- the person's choice ---

    def _pick(self, request: FileRequest, reply: Reply) -> None:
        if not self.chooser:
            raise Refused(errno.ENOSYS, "there is no file window here")
        if len(self.asking) >= PICKS_AT_ONCE or request.id in self.asking:
            raise _no(errno.EBUSY)
        name = os.path.basename(request.name).replace("\0", "")
        question = Pick(request.kind, request.many, request.mimes, "" if name in (".", "..") else name)
        answered = []

        def chosen(paths: list[tuple[str, bool]]) -> None:
            answered.append(True)
            self.asking.pop(request.id, None)
            if self.closed:
                return
            self._do(request, lambda: (self._chosen(request, paths), None), reply)

        self.asking[request.id] = lambda: None
        withdraw = self.chooser(question, chosen)
        if not answered:
            self.asking[request.id] = withdraw

    def _chosen(self, request: FileRequest, paths: list[tuple[str, bool]]) -> dict:
        files, room, left = [], ENTRIES_AT_MOST, 0
        folder = request.kind == "folder"
        for path, writable in paths:
            # Where the person's own links lead is settled now; a link put there later is refused.
            path = os.path.realpath(path)
            try:
                status = os.stat(path)
            except (OSError, ValueError):
                continue
            if not (stat.S_ISDIR if folder else stat.S_ISREG)(status.st_mode):
                continue
            key, entry = self._key(path, writable or request.kind != "open", folder)
            name = os.path.basename(path) or path
            about = _about(key, "", name, status, entry.write)
            room -= len(json.dumps(about)) + 1
            if room < 0 or not _fits_in_a_line(name):
                left += 1
                continue
            self.picked[key] = entry
            files.append(about)
        if not files:
            why = {"why": "cancelled", "errno": errno.ECANCELED}
            return {"id": request.id, "ok": False, **why}
        return {"id": request.id, "ok": True, "files": files, **({"left": left} if left else {})}

    def _key(self, path: str, write: bool, folder: bool) -> tuple[str, Entry]:
        """The same key for the same file, as on Android an app knows a document again by its address."""
        for known in (self.picked, self.store.kept):
            for key, entry in known.items():
                if (entry.path, entry.folder) == (path, folder):
                    new = Entry(path, write or entry.write, folder)
                    if new != entry and key in self.store.kept:
                        self.store.keep(key, new)
                    return key, new
        return secrets.token_hex(16), Entry(path, write, folder)
