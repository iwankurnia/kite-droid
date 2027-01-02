"""The desktop's clipboard and drag and drop, for one app.

Whether the app may read or write is decided here, by what this side saw: its window has the keyboard, and
for putting something there the person has just pressed in it. Nothing is read before the app asks, nothing
is told of a change, and every read has a limit of size and of time."""

import json
import os
import stat
import sys
import time
from collections.abc import Callable
from urllib.parse import unquote, urlsplit

from gi.repository import Gdk, Gio, GLib, GObject

from . import messages
from .door import opening
from .messages import ClipRequest

PRESS_SECONDS = 5
# One text or rich text, and what a program may take to give all of one clipboard or drop.
WORDS_AT_MOST = 1 << 20
PICTURE_AT_MOST = 32 << 20
PATIENCE_SECONDS = 3
FILES_AT_MOST = 16
TEXTS = ("text/plain;charset=utf-8", "UTF8_STRING", "text/plain")
PICTURES = ("image/png", "image/jpeg")
# What password managers put beside a password; clipboard histories then leave it out.
SECRET = "x-kde-passwordManagerHint"
# The one type of a drag that the app does not let out of itself.
INSIDE = "application/x-kitedroid-inside"


def words_file(words: dict) -> int:
    """Text and rich text for the app, as a file: they may be longer than a line."""
    handle = os.memfd_create("kite-droid-words", os.MFD_CLOEXEC)
    os.write(handle, json.dumps(words).encode())
    os.lseek(handle, 0, os.SEEK_SET)
    return handle


def read_words(handle: int) -> dict:
    """What the app sent as its text and rich text."""
    status = os.fstat(handle)
    # Twice the limit of each: what JSON adds.
    if not stat.S_ISREG(status.st_mode) or status.st_size > 4 * WORDS_AT_MOST:
        raise opening.Refused("too much text")
    try:
        said = json.loads(os.pread(handle, status.st_size, 0))
    except (ValueError, RecursionError):
        raise opening.Refused("that is no text") from None
    if not isinstance(said, dict):
        raise opening.Refused("that is no text")
    found = {name: said[name] for name in ("text", "html") if isinstance(said.get(name), str)}
    if any(len(value) > WORDS_AT_MOST for value in found.values()):
        raise opening.Refused("too much text")
    return {name: messages.whole_letters(value) for name, value in found.items()}


def uri_paths(listed: str) -> list[str]:
    """The files of this computer in a `text/uri-list`; nothing else of it is taken."""
    found = []
    for line in listed.splitlines():
        if not line or line.startswith("#"):
            continue
        try:
            parts = urlsplit(line.strip())
        except ValueError:
            # Another program's, and no address: "file://[".
            continue
        if parts.scheme == "file" and parts.netloc in ("", "localhost"):
            path = unquote(parts.path)
            if path.startswith("/") and "\0" not in path:
                found.append(path)
    return found[:FILES_AT_MOST]


def picture_of(files: list[tuple[str, str]]) -> bytes:
    """A lone picture's contents: it is also offered as itself, for programs that paste no files."""
    if len(files) != 1 or files[0][1] not in PICTURES or os.path.getsize(files[0][0]) > PICTURE_AT_MOST:
        return b""
    with open(files[0][0], "rb") as picture:
        return picture.read()


def offered(
    words: dict, files: list[tuple[str, str]], sensitive: bool, picture: bytes = b""
) -> Gdk.ContentProvider:
    """What the desktop's programs are offered: text, rich text, files as (path of our copy, type), and
    `picture_of` them, which is read elsewhere: this runs on the main loop."""
    parts = []
    if "text" in words:
        parts.append(Gdk.ContentProvider.new_for_value(words["text"]))
    if "html" in words:
        parts.append(_bytes("text/html", words["html"].encode(errors="replace")))
    if files:
        listed = [Gio.File.new_for_path(path) for path, _ in files]
        value = GObject.Value(Gdk.FileList, Gdk.FileList.new_from_list(listed))
        parts.append(Gdk.ContentProvider.new_for_value(value))
    if picture:
        parts.append(_bytes(files[0][1], picture))
    if sensitive:
        parts.append(_bytes(SECRET, b"secret"))
    return Gdk.ContentProvider.new_union(parts)


def _bytes(mime: str, data: bytes) -> Gdk.ContentProvider:
    return Gdk.ContentProvider.new_for_bytes(mime, GLib.Bytes.new(data))


def _decoded(data: bytes) -> str:
    # Some browsers write their rich text in UTF-16.
    coding = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8"
    return data.decode(coding, errors="replace").rstrip("\0")


class Reading:
    """Takes what a clipboard or a drop (`source`) holds, part by part, and gives up after a while. `done`
    gets {mime kind: bytes}; a part that is too large or does not come is left out."""

    def __init__(self, source, formats: list[str], done: Callable[[dict[str, bytes]], None]) -> None:
        self.source, self.done = source, done
        self.found: dict[str, bytes] = {}
        self.wanted: list[tuple[str, str, int]] = []
        if "text/uri-list" in formats:
            self.wanted.append(("files", "text/uri-list", WORDS_AT_MOST))
        elif picture := next((one for one in PICTURES if one in formats), None):
            self.wanted.append((picture, picture, PICTURE_AT_MOST))
        if text := next((one for one in TEXTS if one in formats), None):
            self.wanted.append(("text", text, WORDS_AT_MOST))
        if "text/html" in formats:
            self.wanted.append(("html", "text/html", WORDS_AT_MOST))
        self.cancel = Gio.Cancellable()
        self.timer = GLib.timeout_add_seconds(PATIENCE_SECONDS, self._late)
        self._next()

    def _late(self) -> bool:
        self.timer = 0
        self.cancel.cancel()
        self._end()
        return False

    def _end(self) -> None:
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        if done := self.done:
            self.done = None
            done(self.found)

    def _next(self) -> None:
        if not self.done:
            return
        if not self.wanted:
            self._end()
            return
        kind, mime, limit = self.wanted.pop(0)
        data = bytearray()

        def piece(stream: Gio.InputStream, result: Gio.AsyncResult) -> None:
            try:
                more = stream.read_bytes_finish(result).get_data()
            except GLib.Error:
                self._next()
                return
            data.extend(more or b"")
            if more and len(data) <= limit:
                stream.read_bytes_async(65536, GLib.PRIORITY_DEFAULT, self.cancel, piece)
                return
            if len(data) <= limit:
                self.found[kind] = bytes(data)
            stream.close_async(GLib.PRIORITY_DEFAULT, None, None)
            self._next()

        def opened(source, result: Gio.AsyncResult) -> None:
            try:
                stream, _ = source.read_finish(result)
            except GLib.Error:
                self._next()
                return
            stream.read_bytes_async(65536, GLib.PRIORITY_DEFAULT, self.cancel, piece)

        self.source.read_async([mime], GLib.PRIORITY_DEFAULT, self.cancel, opened)


class Clipboard:
    """`focused` says whether the app's window has the keyboard. `files` gives keys (door/files.py) and
    `copies` takes what leaves; both are used in the app's file thread, which `run` is."""

    def __init__(
        self,
        focused: Callable[[], bool],
        run: Callable,
        files,
        copies: opening.Copies,
        board: Callable[[], Gdk.Clipboard],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.focused, self.run, self.files, self.copies = focused, run, files, copies
        self.board, self.clock = board, clock
        self.pressed_at: float | None = None
        # What we last put on the clipboard: it is the app's own for as long as it is still there.
        self.ours: Gdk.ContentProvider | None = None
        self.reading = False

    def pressed(self) -> None:
        self.pressed_at = self.clock()

    def may_write(self) -> bool:
        recent = self.pressed_at is not None and self.clock() - self.pressed_at <= PRESS_SECONDS
        return recent and self.focused()

    def _mine(self) -> bool:
        return self.ours is not None and self.board().get_content() is self.ours

    def take(self, request: ClipRequest, reply: Callable[..., None]) -> None:
        """Takes over the request's files. `reply(answer, handle)`, where the handle goes to the app."""

        def answer(handle: int | None = None, why: str = "", **more) -> None:
            said = {"id": request.id, "ok": not why, **more, **({"why": why} if why else {})}
            reply(said | ({"file": True} if handle is not None else {}), handle)

        if request.do == "clip-set":
            self._set(request, answer)
        elif request.do == "clip-clear":
            # Only what is still the app's own: nothing that the person copied elsewhere.
            if self._mine():
                self.board().set_content(None)
            self.ours = None
            answer()
        elif not self.focused():
            answer(why="the app is not in front")
        elif request.do == "clip-peek":
            formats = self.board().get_formats().get_mime_types()
            answer(mimes=self.kinds(formats), mine=self._mine(), sensitive=SECRET in formats)
        elif self._mine():
            answer(mine=True)
        elif self.reading:
            answer(why="busy")
        else:
            self._get(answer)

    @staticmethod
    def kinds(formats: list[str]) -> list[str]:
        """Android's types for what is there, without reading any of it."""
        found = []
        if "text/uri-list" in formats:
            found.append("text/uri-list")
        found += [one for one in PICTURES if one in formats][:1]
        if any(one in formats for one in TEXTS):
            found.append("text/plain")
        if "text/html" in formats:
            found.append("text/html")
        return found

    # --- the app puts something there ---

    def _set(self, request: ClipRequest, answer: Callable) -> None:
        if not self.may_write():
            request.close()
            answer(why="the person has not just pressed anything in the app")
            return

        def put(words: dict, files: list[tuple[str, str]], picture: bytes) -> None:
            if not self.focused():
                answer(why="the app is not in front")
                return
            self.ours = offered(words, files, request.sensitive, picture)
            self.board().set_content(self.ours)
            answer()

        self.collect(request, put, lambda why: answer(why=why))

    def collect(
        self, request: ClipRequest, then: Callable[[dict, list, bytes], None], failed: Callable[[str], None]
    ) -> None:
        """Reads the app's words and copies its files; takes over the request's descriptors."""
        handles, request.files = request.files, ()

        def job() -> object:
            try:
                words = read_words(handles[0]) if request.words else {}
                rest = handles[1:] if request.words else handles
                files = [
                    (str(self.copies.take(handle, name, mime)), mime)
                    for handle, (name, mime) in zip(rest, request.named, strict=True)
                ]
                return words, files, picture_of(files)
            except opening.Refused as error:
                return str(error)
            except OSError:
                return "it could not be copied"
            finally:
                for handle in handles:
                    os.close(handle)

        def done(result: object) -> None:
            if isinstance(result, str):
                failed(result)
            elif not any(result):
                failed("there is nothing in it")
            else:
                then(*result)

        if not self.run(job, done):
            for handle in handles:
                os.close(handle)
            failed("busy")

    # --- the app takes what is there ---

    def _get(self, answer: Callable) -> None:
        board = self.board()
        formats = board.get_formats().get_mime_types()
        self.reading = True

        def read(found: dict[str, bytes]) -> None:
            def given(words: dict, files: list[dict]) -> None:
                self.reading = False
                # It may have lost the keyboard while the other program took its time.
                if not self.focused():
                    answer(why="the app is not in front")
                    return
                handle = words_file(words) if words else None
                answer(handle, files=files, sensitive=SECRET in formats)

            self.give(found, given)

        Reading(board, formats, read)

    def give(self, found: dict[str, bytes], then: Callable[[dict, list[dict]], None]) -> None:
        """What was read, as words and as keys of files; the files are refused as opened ones are."""
        words = {name: _decoded(found[name]) for name in ("text", "html") if name in found}
        paths = uri_paths(_decoded(found["files"])) if "files" in found else []
        pictures = [(mime, found[mime]) for mime in PICTURES if mime in found]
        if paths:
            # The list of files also comes as text, which says nothing more than they do.
            words = {}

        def job() -> list[dict]:
            files = []
            ours = os.path.realpath(self.copies.folder) + "/"
            for path in paths:
                # A copy that another app put there is the person's to paste.
                if about := self.files.offer(path, False, os.path.realpath(path).startswith(ours)):
                    files.append(about)
            for mime, data in pictures:
                handle = os.memfd_create("kite-droid-picture", os.MFD_CLOEXEC)
                try:
                    os.write(handle, data)
                    copy = self.copies.take(handle, "picture", mime)
                    if about := self.files.offer(str(copy), False, ours=True):
                        files.append(about)
                except (opening.Refused, OSError) as error:
                    print(f"kite-droidd: a picture was not pasted: {error}", file=sys.stderr, flush=True)
                finally:
                    os.close(handle)
            return files

        if not self.run(job, lambda files: then(words, files)):
            then(words, [])
