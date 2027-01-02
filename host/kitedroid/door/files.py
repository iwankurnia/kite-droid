"""One app's file requests. A picked file or folder is a random key to the app; a path never goes to it.

Everything is opened through beneath.py, and all checks are made on what is open, never on a name that the
app could have swapped since.

The work is given to `run`, a thread of the app's own (worker.py), as a disk can hang. Only there are `store`
and `picked` touched; `asking` and `closed` belong to the main loop.
"""

import contextlib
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
from . import beneath, media, readonly, thumbnails
from .store import Entry, Made, Store
from .trash import Wastebasket

# The folders every app has without asking: what follows "own." in a key.
OWN = ("Pictures", "Videos", "Music", "Downloads")
# Room for an answer's entries: a line is 64 KiB at most.
ENTRIES_AT_MOST = 60_000
# How often a place that cannot be saved to is asked for anew, each time by the person's own hand.
ASKED_AGAIN_AT_MOST = 5
NAMES_TRIED = 1000
LABEL_AT_MOST = 64
# How long the first answer about media waits for the folders to be read, in milliseconds.
MEDIA_PATIENCE = 500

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
    # The folder the window opens in, and why the person is asked once more.
    start: str = ""
    why: str = ""
    # A question of kite-droid's own in place of "open a file" and the like.
    headline: str = ""


# Shows the desktop's file window (backends/base.py, `choose_files`), and gives back what takes it away.
Chooser = Callable[[Pick, Callable[..., None]], Callable[[], None]]
Reply = Callable[[dict, int | None], None]
Answer = tuple[dict, int | None]


@dataclass
class Question:
    """A `pick` that is not answered yet."""

    request: FileRequest
    reply: Reply
    withdraw: Callable[[], None] = lambda: None
    again: int = 0


@dataclass(frozen=True)
class Again:
    why: str


def _inside(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip("/") + "/")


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
        reserved: tuple[str, ...] = (),
        cache: str = "",
        media_index: media.Index | None = None,
    ) -> None:
        """`folders` says where the person's folder for one of `OWN` is. `label` names the app's folders in
        them. Nothing in the `reserved` folders can be picked, nor a folder that holds one of them."""
        # Where the desktop keeps its thumbnails (thumbnails.py); "" for none.
        self.cache = cache
        self.media = media_index
        self.reserved = tuple(os.path.realpath(one) for one in reserved)
        self.store, self.folders, self.wastebasket, self.chooser = store, folders, wastebasket, chooser
        self.run = run or AtOnce()
        clean = "".join(one for one in label if one.isprintable() and one != "/")
        self.label = clean.strip().lstrip(".").strip()[:LABEL_AT_MOST]
        self.picked: dict[str, Entry] = {}
        # What the person opened the app with, or shared with it: as picked, but gone when the app ends.
        self.opened: dict[str, Entry] = {}
        # One file window at a time.
        self.question: Question | None = None
        # The last one ended without a choice: no further one until the person has done something in the app's
        # window.
        self.declined = False
        self.closed = False
        # Runs something on the main loop, at once or after so many milliseconds; daemon.py sets it. A test
        # without a loop has it done where it is asked.
        self.later: Callable = lambda then, delay=0: then() if not delay else None

    def own_folders(self) -> dict[str, str]:
        """The app's folders among the person's that are there, by kind."""
        found = {}
        for kind, made in self.store.made.items():
            with contextlib.suppress(OSError):
                status = os.lstat(made.path)
                if (status.st_dev, status.st_ino) == (made.dev, made.ino) and stat.S_ISDIR(status.st_mode):
                    found[kind] = made.path
        return found

    def forget(self, keys: list[str] | None) -> None:
        """The person takes back what they picked: `keys`, or all of it."""
        if keys is None:
            keys = [*self.store.kept, *self.picked, *self.opened]
            self.store.forget_all()
        for key in keys:
            self.picked.pop(key, None)
            self.opened.pop(key, None)
            self.store.drop(key)

    def close(self) -> None:
        self.closed = True
        self.run.end()
        if self.media:
            self.media.end()
        question, self.question = self.question, None
        if question:
            question.withdraw()

    def touched(self) -> None:
        """The person pressed something in the app's window."""
        self.declined = False

    def withdraw(self) -> None:
        """Takes the open file window away, and tells the app that nothing was chosen."""
        question = self.question
        if question:
            question.withdraw()
            self._finish(question, self._cancelled(question.request.id))

    def handle(self, request: FileRequest, reply: Reply) -> None:
        if request.do == "media":
            self._tell_media(request, reply)
            return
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
        if request.do in ("open", "thumbnail"):
            # First, so that the answer says there is a file only when there is one.
            handle = getattr(self, f"_{request.do}")(request)
            return {"id": request.id, "ok": True, "file": True}, handle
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
        entry = self.picked.get(key) or self.store.kept.get(key) or self.opened.get(key)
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
            if self.media:
                self.media.add(f"own.{kind}", path)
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
            if empty:
                os.ftruncate(held, 0)
            return readonly.reopen(held, flags & ~os.O_TRUNC)

    def _one(self, key: str, entry: Entry, rel: str) -> dict:
        with self._opened(entry, rel, os.O_PATH) as held:
            name = rel.rstrip("/").rpartition("/")[2] or os.path.basename(entry.path)
            return self._told(key, rel, name, held, entry.write)

    def _told(self, key: str, rel: str, name: str, held: int, write: bool) -> dict:
        """What is said of an open file, with `thumb` where the desktop has a picture of it."""
        status = os.fstat(held)
        about = _about(key, rel, name, status, write)
        if stat.S_ISREG(status.st_mode) and thumbnails.found(self.cache, held):
            about["thumb"] = True
        return about

    def _thumbnail(self, request: FileRequest) -> int:
        with self._opened(self._entry(request.key), request.rel, os.O_PATH) as held:
            picture = thumbnails.found(self.cache, held)
            if not picture:
                raise _no(errno.ENOENT)
        return thumbnails.copy(picture)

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
                    about = self._told(request.key, rel, name, held, entry.write)
            except (OSError, Refused):
                continue
            room -= len(json.dumps(about)) + 1
            if room < 0 and files:
                return {"files": files, "next": at}
            files.append(about)
        return {"files": files}

    # --- the index of media ---

    def _tell_media(self, request: FileRequest, reply: Reply) -> None:
        """A page of the index. The first time, it waits a moment for the folders to be read; an app is told
        again when more has come."""
        index = self.media
        if not index:
            reply({"id": request.id, "ok": True, "files": []}, None)
            return
        waiting = [True]

        def answer() -> bool:
            if waiting and not self.closed:
                waiting.clear()
                reply(self._page(request, index.all()), None)
            return False

        if index.start(lambda: self.later(answer)):
            answer()
        else:
            self.later(answer, MEDIA_PATIENCE)

    def _page(self, request: FileRequest, rows: list[dict]) -> dict:
        files, room, answer = [], ENTRIES_AT_MOST, {"id": request.id, "ok": True}
        for at in range(request.start, len(rows)):
            room -= len(json.dumps(rows[at])) + 1
            if room < 0 and files:
                answer["next"] = at
                break
            files.append(rows[at])
        return {**answer, "files": files}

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
        about = self._one(request.key, entry, rel)
        if request.key.startswith("own."):
            about["at"] = f"{media.place(request.key, entry.path)}/{rel}"
        return {"file": about}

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
            if request.key not in self.opened:
                self.store.keep(request.key, self._entry(request.key))
        else:
            self._entry(request.key)
        return {}

    def _kept(self, request: FileRequest) -> dict:
        return {"keys": list(self.store.kept)}

    # --- what the app is opened with ---

    def _hidden(self, path: str) -> bool:
        """In a hidden place of the home folder, or in `bin`: what is written there, the computer may run.
        The person's own pick in the desktop's window may be one; a file on a command line may not."""
        home = os.path.realpath(os.path.expanduser("~"))
        if not _inside(path, home):
            return False
        first = os.path.relpath(path, home).split(os.sep)[0]
        return first.startswith(".") or first == "bin"

    def offer(self, path: str, write: bool, ours: bool = False) -> dict | None:
        """A key for a file that the person, or kite-droid's own share window, gives the app; None where it
        cannot be given. `ours` is a copy that we made of what was shared. Called in the app's file
        thread."""
        path = os.path.realpath(path)
        if not ours and (self.off_limits(path, False) or self._hidden(path)):
            return None
        try:
            status = os.stat(path)
        except (OSError, ValueError):
            return None
        name = os.path.basename(path)
        if not stat.S_ISREG(status.st_mode) or not _fits_in_a_line(name):
            return None
        write = write and os.access(path, os.W_OK)
        key = secrets.token_hex(16)
        self.opened[key] = Entry(path, write, False)
        return _about(key, "", name, status, write)

    # --- the person's choice ---

    def _pick(self, request: FileRequest, reply: Reply) -> None:
        if not self.chooser:
            raise Refused(errno.ENOSYS, "there is no file window here")
        if self.question:
            raise _no(errno.EBUSY)
        if self.declined:
            reply(self._cancelled(request.id), None)
            return
        question = self.question = Question(request, reply)
        self._work(question, self._start_folder, lambda start: self._ask(question, start))

    def _work(self, question: Question, job: Callable, then: Callable) -> None:
        """A step of a pick that touches the disk. `then` gets its result, unless the pick is over by then."""

        def guarded() -> tuple[object, Exception | None]:
            try:
                return job(), None
            except (Refused, OSError, ValueError, Problem) as error:
                return None, error

        def done(result: tuple[object, Exception | None]) -> None:
            value, error = result
            if self.question is not question:
                return
            if error:
                self._finish(question, self._refusal(question.request.id, error))
            else:
                then(value)

        if not self.run(guarded, done):
            self._finish(question, self._refusal(question.request.id, _no(errno.EBUSY)))

    def _finish(self, question: Question, answer: dict) -> None:
        if self.question is question:
            self.question = None
            question.reply(answer, None)

    def _cancelled(self, number: int) -> dict:
        return {"id": number, "ok": False, "why": "cancelled", "errno": errno.ECANCELED}

    def _start_folder(self) -> str:
        """Where the person was last for this app, else Documents: never the root of the disk (T29)."""
        for folder in (self.store.last, self.folders("Documents")):
            if folder and os.path.isdir(folder):
                return folder
        return os.path.expanduser("~")

    def _ask(self, question: Question, start: str, why: str = "") -> None:
        request = question.request
        name = os.path.basename(request.name).replace("\0", "")
        name = "" if name in (".", "..") else name
        pick = Pick(request.kind, request.many, request.mimes, name, start, why)
        answered = []

        def chosen(paths: list[tuple[str, bool]] | None, problem: str = "") -> None:
            answered.append(True)
            if self.question is not question:
                return
            question.withdraw = lambda: None
            if paths is None:
                # Also what a window closed by the desktop's own close button says: no new one on its own.
                self.declined = True
                number = request.id
                self._finish(question, {"id": number, "ok": False, "why": problem, "errno": errno.ENOSYS})
            elif not paths:
                self.declined = True
                self._finish(question, self._cancelled(request.id))
            else:
                self._work(question, lambda: self._chosen(request, paths), taken)

        def taken(result: dict | Again) -> None:
            if not isinstance(result, Again):
                self._finish(question, result)
            elif question.again < ASKED_AGAIN_AT_MOST:
                question.again += 1
                self._work(question, self._start_folder, lambda at: self._ask(question, at, result.why))
            else:
                self.declined = True
                self._finish(question, self._cancelled(request.id))

        withdraw = self.chooser(pick, chosen)
        if not answered:
            question.withdraw = withdraw

    def off_limits(self, path: str, folder: bool) -> bool:
        """kite-droid's own, and folders in which whoever writes decides what the computer runs."""
        home = os.path.realpath(os.path.expanduser("~"))
        if folder and _inside(home, path):
            return True
        if folder and _inside(path, home):
            first = os.path.relpath(path, home).split(os.sep)[0]
            if first.startswith(".") or first == "bin":
                return True
        return any(_inside(path, one) or (folder and _inside(one, path)) for one in self.reserved)

    def _chosen(self, request: FileRequest, paths: list[tuple[str, bool]]) -> dict | Again:
        files, room, left = [], ENTRIES_AT_MOST, 0
        folder = request.kind == "folder"
        for path, writable in paths:
            # Where the person's own links lead is settled now; a link put there later is refused.
            path = os.path.realpath(path)
            name = os.path.basename(path) or path
            if self.off_limits(path, folder):
                return Again(f"“{name}” holds settings or programs and cannot be given to an app")
            if request.kind == "save":
                try:
                    self._create(path)
                except OSError as error:
                    return Again(f"“{name}” cannot be saved there: {os.strerror(error.errno)}")
            try:
                handle = beneath.exactly(path, os.O_PATH)
            except (OSError, ValueError):
                continue
            try:
                status = os.fstat(handle)
            finally:
                os.close(handle)
            if not (stat.S_ISDIR if folder else stat.S_ISREG)(status.st_mode):
                continue
            # The portal does not say that the person ticked "read-only", nor what cannot be written (T28).
            wanted = os.W_OK | os.X_OK if folder else os.W_OK
            write = request.kind == "save" or (writable and os.access(path, wanted))
            key, entry = self._key(path, write, folder)
            about = _about(key, "", name, status, entry.write)
            room -= len(json.dumps(about)) + 1
            if room < 0 or not _fits_in_a_line(name):
                left += 1
                continue
            self.picked[key] = entry
            files.append(about)
            self.store.last = path if folder else os.path.dirname(path)
        if not files:
            return self._cancelled(request.id)
        # A folder that is only remembered: the choice stands where it cannot be written down.
        with contextlib.suppress(OSError):
            self.store.save()
        return {"id": request.id, "ok": True, "files": files, **({"left": left} if left else {})}

    def _create(self, path: str) -> None:
        """A file to save into. What is there is left as it is: the app empties it when it writes."""
        flags = os.O_WRONLY | os.O_CREAT | os.O_NONBLOCK | os.O_NOCTTY | os.O_NOFOLLOW | os.O_CLOEXEC
        # An app that may write there could put a link on the way after the path was settled.
        folder = beneath.exactly(os.path.dirname(path), os.O_PATH | os.O_DIRECTORY)
        try:
            handle = os.open(os.path.basename(path), flags, 0o644, dir_fd=folder)
        finally:
            os.close(folder)
        try:
            if not stat.S_ISREG(os.fstat(handle).st_mode):
                raise OSError(errno.EACCES, os.strerror(errno.EACCES))
        finally:
            os.close(handle)

    def _key(self, path: str, write: bool, folder: bool) -> tuple[str, Entry]:
        """The same key for the same file, as on Android an app knows a document again by its address."""
        for known in (self.picked, self.store.kept):
            for key, entry in list(known.items()):
                if (entry.path, entry.folder) == (path, folder):
                    new = Entry(path, write or entry.write, folder)
                    if new != entry and key in self.store.kept:
                        self.store.keep(key, new)
                    return key, new
        return secrets.token_hex(16), Entry(path, write, folder)
