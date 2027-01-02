"""What an app may say to the desktop side, one class for each message with its checks (docs/PROTOCOL.md).

The app is not trusted, and nothing else in the program reads its JSON. A message that passes owns the files
that came with it; `close` gives them up. Anything wrong is a `BadMessage`, and no file of it stays open.
"""

import fcntl
import json
import mmap
import os
import re
import unicodedata
from collections import deque
from dataclasses import dataclass, field

from . import schedule

LINE_AT_MOST = 64 * 1024
FILES_AT_MOST = 16
VERSION = 1

SIDE_AT_MOST = 8192
STRIDE_AT_MOST = SIDE_AT_MOST * 16
SPARE_AT_MOST = 65536
PLACE_AT_MOST = 2 * SIDE_AT_MOST
LAYERS_AT_MOST = 64
PLANES_AT_MOST = 4
NUMBER = 2**31 - 1
# A notification's key, channel, texts and what a press means. The picture is at most this many pixels a side.
KEY_AT_MOST = 300
BLOB_AT_MOST = 8 * 1024
LABEL_AT_MOST = 128
# A media session's words, its times, and what it can offer.
MEDIA_WORDS_AT_MOST = 1024
MILLISECONDS_AT_MOST = 10**12
# The last moment of an alarm on the person's clock: year 2286. What is later is bounded by the schedule.
EPOCH_AT_MOST = 10**13
TOKEN = re.compile(r"[0-9A-Za-z._-]{1,64}")
MEDIA_CAN = ("play", "pause", "stop", "next", "previous", "seek")
PICTURE_SIDE = 256
NOTE_TEXTS = (("title", 1024), ("text", 4096), ("channel", 256), ("group", 256))
TITLE_AT_MOST = 256
HALVES = re.compile("[\ud800-\udfff]")
# Control and format characters, half a character, and breaks. Not str.isprintable: Android may know letters
# that this Python's Unicode does not have yet.
NOT_IN_A_TITLE = frozenset(["Cc", "Cf", "Cs", "Zl", "Zp"])
COLOUR_AT_MOST = 0xFFFFFF
# CSS names, those that Android's pointer shapes turn into (runtime/java/org/kitedroid/window/Pointer.java).
CURSORS = frozenset(
    [
        "default",
        "context-menu",
        "help",
        "pointer",
        "progress",
        "wait",
        "cell",
        "crosshair",
        "text",
        "vertical-text",
        "alias",
        "copy",
        "none",
        "not-allowed",
        "grab",
        "grabbing",
        "all-scroll",
        "col-resize",
        "row-resize",
        "n-resize",
        "e-resize",
        "ns-resize",
        "ew-resize",
        "nesw-resize",
        "nwse-resize",
        "zoom-in",
        "zoom-out",
    ]
)
# What an app may ask about files (docs/PROTOCOL.md, "Files").
FILE_REQUESTS = (
    "pick",
    "open",
    "about",
    "list",
    "make",
    "rename",
    "delete",
    "keep",
    "kept",
    "thumbnail",
    "media",
)
# The folders that an app may ask the person for (permissions.ASKED_FOR).
PERMIT_KINDS = ("pictures", "videos", "music", "camera", "microphone", "notifications")
OPEN_MODES = ("r", "w", "wt", "wa", "rw", "rwt")
PICK_KINDS = ("open", "save", "folder")
TEXT_AT_MOST = 4096
MIMES_AT_MOST = 64
MIME = re.compile(r"[A-Za-z0-9.+_-]{1,64}/(\*|[A-Za-z0-9.+_-]{1,64})")
FIELDS = ("text", "number", "phone", "uri", "email", "password", "pin")
SERIAL = 2**63 - 1

F_GET_SEALS = 1034  # linux/fcntl.h
F_SEAL_SHRINK = 2

# DRM's names for four bytes a pixel. "AR24" is blue, green, red, alpha in memory; "AB24" red first.
FOURCC = {name: int.from_bytes(name.encode(), "little") for name in ("AR24", "XR24", "AB24", "XB24")}
LINEAR = 0


class BadMessage(Exception):
    """The connection is closed for this. The text says what was wrong, for the log."""


@dataclass
class Message:
    files: tuple[int, ...] = field(default=(), kw_only=True)

    def close(self) -> None:
        for handle in self.files:
            os.close(handle)
        self.files = ()


@dataclass
class Hello(Message):
    id: int
    version: int


@dataclass
class ChildRequest(Message):
    """The app wants one more process of its own; it says nothing about it."""

    id: int


@dataclass
class UnknownRequest(Message):
    id: int
    do: str


# What goes to the desktop's programs (outward.py).
OUTWARD = ("open-uri", "open-file", "share", "open-settings")
SHARED_AT_MOST = 12_000
SUBJECT_AT_MOST = 998


@dataclass
class OutwardRequest(Message):
    """`named` holds a name and a type for each of `files`, in their order."""

    id: int
    do: str
    uri: str = ""
    text: str = ""
    subject: str = ""
    named: tuple[tuple[str, str], ...] = ()


# The clipboard and a drag out of the app (clipboard.py, drag.py).
CLIPS = ("clip-set", "clip-get", "clip-peek", "clip-clear", "drag-start")


@dataclass
class ClipRequest(Message):
    """With `words`, the first of `files` holds text and rich text; `named` tells of the others. `outside` is
    a drag that may leave the app."""

    id: int
    do: str
    words: bool = False
    sensitive: bool = False
    outside: bool = False
    named: tuple[tuple[str, str], ...] = ()


@dataclass
class PermitRequest(Message):
    """The app wants the person asked for some of permissions.ASKED_FOR."""

    id: int
    what: tuple[str, ...]


@dataclass
class CameraRequest(Message):
    """The app wants the socket on which it asks for cameras (docs/camera.md)."""

    id: int


@dataclass
class ScreenRequest(Message):
    """The app wants to share the screen (docs/screen.md): "start" asks the person for the socket, "show"
    says that pictures are to come now."""

    id: int
    do: str


@dataclass
class SoundRequest(Message):
    """The app wants the socket on which it asks for streams (docs/sound.md)."""

    id: int


@dataclass
class FileRequest(Message):
    """One of `FILE_REQUESTS`. Only the fields that `do` has are set; what a name may be is door/'s to say."""

    id: int
    do: str
    key: str = ""
    rel: str = ""
    name: str = ""
    mode: str = "r"
    folder: bool = False  # `dir` in the message
    off: bool = False
    start: int = 0  # `from` in the message
    kind: str = "open"
    many: bool = False
    mimes: tuple[str, ...] = ()


@dataclass
class Plane:
    offset: int
    stride: int


@dataclass
class Buffer(Message):
    """A graphics buffer: one file for each plane."""

    layer: int
    buf: int
    w: int
    h: int
    fourcc: int
    modifier: int
    planes: tuple[Plane, ...]


@dataclass
class Shm(Message):
    """Plain memory: one sealed memfd."""

    layer: int
    buf: int
    w: int
    h: int
    fourcc: int
    stride: int


@dataclass
class Placed:
    layer: int
    buf: int
    x: int
    y: int
    w: int
    h: int
    dim: int
    crop: tuple[int, int, int, int] | None = None  # x, y, w, h in the window: nothing is shown outside


@dataclass
class Present(Message):
    """`files` holds the fences: all must be passed before the picture is shown."""

    layers: tuple[Placed, ...]
    seq: int


@dataclass
class Unbuffer(Message):
    layer: int
    buf: int


@dataclass
class Title(Message):
    """The front screen's name and accent colour, as red, green and blue in one number."""

    text: str
    colour: int | None = None


@dataclass
class Cursor(Message):
    name: str


@dataclass
class TextInput(Message):
    """Whether a text field has the focus; if so where its cursor is, in the app's pixels."""

    on: bool
    x: int = 0
    y: int = 0
    h: int = 1
    kind: str = "text"


@dataclass
class Pong(Message):
    """The app's main thread has come to the `ping` of this number."""

    n: int


@dataclass
class Saved(Message):
    """The app has put away what it had, as `save` of this number asked."""

    n: int


@dataclass
class ForegroundService(Message):
    """The app says that a service of its must go on, or none any more: a claim (life_rules.py). `microphone`
    says that one of them is for the microphone, `screen` that one is for sharing the screen."""

    on: bool
    microphone: bool = False
    screen: bool = False


@dataclass
class NoScreens(Message):
    """The app has closed its last screen and stays for a service."""


@dataclass
class Ready(Message):
    """An app that was started without a window is there."""


@dataclass
class Media(Message):
    """The app's media session: `words` for `mpris.State`, or None where there is none. `size` as with a
    notification; `same` where the picture is the one sent before."""

    words: dict | None = None
    size: tuple[int, int] | None = None
    same: bool = False


@dataclass
class Notify(Message):
    """A notification. `size` is the picture's width and height; `files` then holds its pixels."""

    key: str = ""
    channel_name: str = ""
    words: dict = field(default_factory=dict)
    size: tuple[int, int] | None = None


@dataclass
class Unnotify(Message):
    """`key` "" takes back all of the app's."""

    key: str = ""


@dataclass
class Alarm(Message):
    """An alarm to be set. `at` is in ms on the person's clock (`wall`), or else from now; `window` below 0
    is left to us, 0 is exact; `every` 0 does not repeat; `live` is rung only while the process lives."""

    token: str = ""
    at: int = 0
    wall: bool = False
    window: int = -1
    every: int = 0
    live: bool = False


@dataclass
class Job(Message):
    """A job to be scheduled; times in ms, 0 where it names none."""

    token: str = ""
    delay: int = 0
    deadline: int = 0
    every: int = 0
    flex: int = 0
    network: str = ""
    charging: bool = False
    idle: bool = False
    persisted: bool = False
    backoff: int = 30_000
    doubling: bool = True


@dataclass
class Unschedule(Message):
    """`token` "" takes back all of the app's alarms, or with `jobs` all of its jobs."""

    token: str = ""
    jobs: bool = False


@dataclass
class JobDone(Message):
    token: str = ""
    again: bool = False


@dataclass
class Background(Message):
    """The person went back from the first screen: the window goes out of the way."""


def _whole(about: dict, name: str, low: int, high: int) -> int:
    value = about.get(name)
    # A bool is an int to Python, and 1.0 is not one here.
    if type(value) is not int or not low <= value <= high:
        raise BadMessage(f"{name} is not a number from {low} to {high}")
    return value


def _list(about: dict, name: str, low: int, high: int) -> list[dict]:
    value = about.get(name)
    if not isinstance(value, list) or not low <= len(value) <= high:
        raise BadMessage(f"{name} is not a list of {low} to {high}")
    if not all(isinstance(item, dict) for item in value):
        raise BadMessage(f"{name} holds something that is not an object")
    return value


def _text(about: dict, name: str, missing: str | None = None, most: int = TEXT_AT_MOST) -> str:
    value = about.get(name, missing)
    if not isinstance(value, str) or len(value) > most:
        raise BadMessage(f"{name} is not a text of up to {most} characters")
    return value


def whole_letters(text: str) -> str:
    """JSON can hold half a letter (`\\ud800`), which GTK and D-Bus refuse with an error. Not for the names of
    files: in Python such halves stand for bytes that are no UTF-8, and a file may have them."""
    return HALVES.sub("\ufffd", text)


def _yes(about: dict, name: str) -> bool:
    value = about.get(name, False)
    if not isinstance(value, bool):
        raise BadMessage(f"{name} is not true or false")
    return value


def _one_of(about: dict, name: str, among: tuple[str, ...]) -> str:
    value = _text(about, name)
    if value not in among:
        raise BadMessage(f"{name} is none of {', '.join(among)}")
    return value


def _file_request(number: int, do: str, about: dict) -> FileRequest:
    request = FileRequest(number, do)
    if do == "pick":
        request.kind = _one_of(about, "kind", PICK_KINDS)
        request.many = _yes(about, "many")
        request.name = _text(about, "name", "")
        mimes = about.get("mimes", [])
        if not isinstance(mimes, list) or len(mimes) > MIMES_AT_MOST:
            raise BadMessage(f"mimes is not a list of up to {MIMES_AT_MOST}")
        if not all(isinstance(one, str) for one in mimes):
            raise BadMessage("mimes holds something that is not a text")
        # "*/*" and what is no type at all would only narrow the choice by mistake.
        request.mimes = tuple(one for one in mimes if MIME.fullmatch(one))
        return request
    if do == "kept":
        return request
    if do == "media":
        request.start = _whole({"from": 0, **about}, "from", 0, NUMBER)
        return request
    request.key = _text(about, "key")
    if do == "keep":
        request.off = _yes(about, "off")
        return request
    request.rel = _text(about, "rel", "")
    if do == "open":
        request.mode = _one_of({"mode": "r", **about}, "mode", OPEN_MODES)
    elif do == "list":
        request.start = _whole({"from": 0, **about}, "from", 0, NUMBER)
    elif do in ("make", "rename"):
        request.name = _text(about, "name")
        request.folder = do == "make" and _yes(about, "dir")
    return request


def _fourcc(about: dict) -> int:
    value = about.get("fourcc")
    if type(value) is not int or value not in FOURCC.values():
        raise BadMessage("fourcc is none of the four formats")
    return value


def _size_of(handle: int) -> int:
    try:
        return os.lseek(handle, 0, os.SEEK_END)
    except OSError as error:
        raise BadMessage(f"a buffer's file has no size: {error.strerror}") from error


def _buffer(about: dict, files: list[int]) -> Buffer:
    planes = tuple(
        Plane(_whole(one, "offset", 0, NUMBER), _whole(one, "stride", 1, STRIDE_AT_MOST))
        for one in _list(about, "planes", 1, PLANES_AT_MOST)
    )
    buffer = Buffer(
        _whole(about, "layer", 0, NUMBER),
        _whole(about, "buf", 0, NUMBER),
        _whole(about, "w", 1, SIDE_AT_MOST),
        _whole(about, "h", 1, SIDE_AT_MOST),
        _fourcc(about),
        _whole(about, "modifier", 0, 2**64 - 1),
        planes,
    )
    for number, (plane, handle) in enumerate(zip(planes, files, strict=True)):
        # Only a plain layout says how much a plane needs; others are the driver's to judge.
        rows = buffer.h if buffer.modifier == LINEAR and number == 0 else 0
        if plane.offset + max(plane.stride * rows, 1) > _size_of(handle):
            raise BadMessage("a plane lies outside its buffer")
    return buffer


def _shm(about: dict, files: list[int]) -> Shm:
    width = _whole(about, "w", 1, SIDE_AT_MOST)
    shm = Shm(
        _whole(about, "layer", 0, NUMBER),
        _whole(about, "buf", 0, NUMBER),
        width,
        _whole(about, "h", 1, SIDE_AT_MOST),
        _fourcc(about),
        _whole(about, "stride", 4 * width, STRIDE_AT_MOST),
    )
    # T80: memory that the app could shorten later would end us with SIGBUS.
    try:
        seals = fcntl.fcntl(files[0], F_GET_SEALS)
    except OSError as error:
        raise BadMessage("shm is not a memfd") from error
    if not seals & F_SEAL_SHRINK:
        raise BadMessage("shared memory without a seal against shortening")
    # In huge pages the app can still make a hole, and reading one ends us too where none is left to fill it.
    if os.fstatvfs(files[0]).f_bsize != mmap.PAGESIZE:
        raise BadMessage("shared memory in huge pages")
    size = _size_of(files[0])
    if size < shm.stride * shm.h:
        raise BadMessage("shared memory smaller than its picture")
    # All of it is mapped, so it may not be much more than the picture: rounding up, and what the app drew
    # in 16 bits a pixel, which lies behind it (runtime/native/buffers.c).
    if size > 2 * shm.stride * shm.h + SPARE_AT_MOST:
        raise BadMessage("shared memory far larger than its picture")
    return shm


def _crop(about: dict) -> tuple[int, int, int, int] | None:
    if "crop" not in about:
        return None
    crop = about["crop"]
    if not isinstance(crop, list) or len(crop) != 4:
        raise BadMessage("crop is not four numbers")
    named = dict(zip("xywh", crop, strict=True))
    return (
        _whole(named, "x", -PLACE_AT_MOST, PLACE_AT_MOST),
        _whole(named, "y", -PLACE_AT_MOST, PLACE_AT_MOST),
        _whole(named, "w", 1, SIDE_AT_MOST),
        _whole(named, "h", 1, SIDE_AT_MOST),
    )


def _present(about: dict, files: list[int]) -> Present:
    layers = tuple(
        Placed(
            _whole(one, "layer", 0, NUMBER),
            _whole(one, "buf", 0, NUMBER),
            _whole(one, "x", -PLACE_AT_MOST, PLACE_AT_MOST),
            _whole(one, "y", -PLACE_AT_MOST, PLACE_AT_MOST),
            _whole(one, "w", 1, SIDE_AT_MOST),
            _whole(one, "h", 1, SIDE_AT_MOST),
            _whole(one, "dim", 0, 255),
            _crop(one),
        )
        for one in _list(about, "layers", 0, LAYERS_AT_MOST)
    )
    if len({one.layer for one in layers}) != len(layers):
        raise BadMessage("a layer is shown twice")
    return Present(layers, _whole(about, "seq", 0, SERIAL))


def _unbuffer(about: dict, files: list[int]) -> Unbuffer:
    return Unbuffer(_whole(about, "layer", 0, NUMBER), _whole(about, "buf", 0, NUMBER))


def _title(about: dict, files: list[int]) -> Title:
    text = about.get("text")
    if (
        not isinstance(text, str)
        or len(text) > TITLE_AT_MOST
        or any(unicodedata.category(one) in NOT_IN_A_TITLE for one in text)
    ):
        raise BadMessage(f"text is not a line of up to {TITLE_AT_MOST} characters")
    colour = _whole(about, "colour", 0, COLOUR_AT_MOST) if "colour" in about else None
    return Title(text, colour)


def _cursor(about: dict, files: list[int]) -> Cursor:
    name = about.get("name")
    if not isinstance(name, str) or name not in CURSORS:
        raise BadMessage("name is no cursor's")
    return Cursor(name)


def _text_input(about: dict, files: list[int]) -> TextInput:
    on = about.get("on")
    if not isinstance(on, bool):
        raise BadMessage("on is not true or false")
    if not on:
        return TextInput(False)
    kind = about.get("kind")
    if not isinstance(kind, str) or kind not in FIELDS:
        raise BadMessage("kind is no kind of field")
    return TextInput(
        True,
        _whole(about, "x", -PLACE_AT_MOST, PLACE_AT_MOST),
        _whole(about, "y", -PLACE_AT_MOST, PLACE_AT_MOST),
        _whole(about, "h", 1, SIDE_AT_MOST),
        kind,
    )


def _pong(about: dict, files: list[int]) -> Pong:
    return Pong(_whole(about, "n", 0, NUMBER))


def _saved(about: dict, files: list[int]) -> Saved:
    return Saved(_whole(about, "n", 0, NUMBER))


def _service(about: dict, files: list[int]) -> ForegroundService:
    on = about.get("on")
    if type(on) is not bool:
        raise BadMessage("on is not true or false")
    microphone = about.get("microphone", False)
    if type(microphone) is not bool:
        raise BadMessage("microphone is not true or false")
    screen = about.get("screen", False)
    if type(screen) is not bool:
        raise BadMessage("screen is not true or false")
    return ForegroundService(on, microphone, screen)


def _empty(about: dict, files: list[int]) -> NoScreens:
    return NoScreens()


def _ready(about: dict, files: list[int]) -> Ready:
    return Ready()


def _blob(about: dict) -> str:
    return _text(about, "blob", "", BLOB_AT_MOST)


def _notify(about: dict, files: list[int]) -> Notify:
    words: dict = {name: _text(about, name, "", most) for name, most in NOTE_TEXTS}
    words |= {name: _yes(about, name) for name in ("quiet", "service", "summary", "screen")}
    words["blob"] = _blob(about)
    words["progress"] = _whole(about, "progress", 0, 100) if "progress" in about else None
    words["buttons"] = tuple(
        {
            "label": _text(one, "label", "", LABEL_AT_MOST),
            "screen": _yes(one, "screen"),
            "reply": _yes(one, "reply"),
            "blob": _blob(one),
        }
        for one in (_list(about, "buttons", 0, 3) if "buttons" in about else [])
    )
    size = _picture(about, files)
    return Notify(
        key=_text(about, "key", most=KEY_AT_MOST),
        channel_name=_text(about, "channel_name", "", TITLE_AT_MOST),
        words=words,
        size=size,
        files=tuple(files),
    )


def _media(about: dict, files: list[int]) -> Media:
    # Nobody would close a picture that belongs to no session, or that came beside "the same as before".
    if files and ("art" in about or not _yes(about, "on")):
        raise BadMessage("a picture that is not asked for")
    if not _yes(about, "on"):
        return Media(words=None)
    words: dict = {name: _text(about, name, "", MEDIA_WORDS_AT_MOST) for name in ("title", "artist", "album")}
    words["status"] = _one_of(about, "state", ("playing", "paused", "stopped"))
    words["duration"] = _whole(about, "duration", 0, MILLISECONDS_AT_MOST)
    words["position"] = _whole(about, "position", 0, MILLISECONDS_AT_MOST)
    words["speed"] = _whole(about, "speed", 0, 1600) / 100
    can = about.get("can")
    if not isinstance(can, list) or len(can) > len(MEDIA_CAN) or not all(one in MEDIA_CAN for one in can):
        raise BadMessage("can is not a list of what a player can do")
    words["can"] = frozenset(can)
    return Media(words=words, size=_picture(about, files), same="art" in about, files=tuple(files))


def _picture(about: dict, files: list[int]) -> tuple[int, int] | None:
    """The width and height of the pixels that came with a message, where some did."""
    if "width" not in about:
        return None
    size = (_whole(about, "width", 1, PICTURE_SIDE), _whole(about, "height", 1, PICTURE_SIDE))
    try:
        # Only plain memory has seals: reading it cannot hang, whatever else the app could hand over.
        fcntl.fcntl(files[0], F_GET_SEALS)
    except OSError as error:
        raise BadMessage("a picture that is not plain memory") from error
    return size


def _unnotify(about: dict, files: list[int]) -> Unnotify:
    return Unnotify(key=_text(about, "key", "", KEY_AT_MOST))


def _token(about: dict, may_be_empty: bool = False) -> str:
    token = _text(about, "token", None, schedule.TOKEN_AT_MOST)
    if not (may_be_empty and not token) and not TOKEN.fullmatch(token):
        raise BadMessage("token is not a token")
    return token


def _milliseconds(about: dict, name: str, missing: int = 0, least: int = 0) -> int:
    return _whole({name: missing} | about, name, least, MILLISECONDS_AT_MOST)


def _alarm(about: dict, files: list[int]) -> Alarm:
    wall = _yes(about, "wall")
    return Alarm(
        token=_token(about),
        # A time on the person's clock needs more room than one from now.
        at=_whole(about, "at", -MILLISECONDS_AT_MOST, EPOCH_AT_MOST if wall else MILLISECONDS_AT_MOST),
        wall=wall,
        window=_milliseconds(about, "window", -1, -1),
        every=_milliseconds(about, "every"),
        live=_yes(about, "live"),
    )


def _job(about: dict, files: list[int]) -> Job:
    return Job(
        token=_token(about),
        **{name: _milliseconds(about, name) for name in ("delay", "deadline", "every", "flex")},
        backoff=_milliseconds(about, "backoff", 30_000),
        network=_text(about, "network", "", 16) and _one_of(about, "network", ("any", "unmetered")),
        **{name: _yes(about, name) for name in ("charging", "idle", "persisted", "doubling")},
    )


def _unschedule(about: dict, files: list[int]) -> Unschedule:
    return Unschedule(token=_token(about, may_be_empty=True), jobs=_yes(about, "jobs"))


def _job_done(about: dict, files: list[int]) -> JobDone:
    return JobDone(token=_token(about), again=_yes(about, "again"))


def _background(about: dict, files: list[int]) -> Background:
    return Background()


def _file_count(kind: str, about: dict) -> int:
    """Each line says by its fields how many files are its own."""
    if kind == "buffer":
        return len(_list(about, "planes", 1, PLANES_AT_MOST))
    if kind == "shm":
        return 1
    if kind in ("notify", "media"):
        return 1 if "width" in about else 0
    if kind == "present":
        return _whole(about, "fences", 0, FILES_AT_MOST) if "fences" in about else 0
    return 0


EVENTS = {
    "buffer": _buffer,
    "shm": _shm,
    "present": _present,
    "unbuffer": _unbuffer,
    "title": _title,
    "cursor": _cursor,
    "text-input": _text_input,
    "background": _background,
    "pong": _pong,
    "saved": _saved,
    "service": _service,
    "empty": _empty,
    "ready": _ready,
    "media": _media,
    "notify": _notify,
    "unnotify": _unnotify,
    "alarm": _alarm,
    "job": _job,
    "unschedule": _unschedule,
    "job_done": _job_done,
}


def _outward(number: int, do: str, about: dict, waiting: deque[int]) -> OutwardRequest:
    request = OutwardRequest(number, do)
    named = []
    if do == "open-uri":
        request.uri = _text(about, "uri", most=2 * TEXT_AT_MOST)
    elif do == "open-file":
        named = [about]
    elif do == "share":
        request.text = whole_letters(_text(about, "text", "", SHARED_AT_MOST))
        request.subject = whole_letters(_text(about, "subject", ""))[:SUBJECT_AT_MOST]
        named = _list(about, "files", 0, FILES_AT_MOST)
    request.named = tuple((_text(one, "name", ""), _text(one, "mime", "")) for one in named)
    if len(request.named) > len(waiting):
        raise BadMessage(f"{do} came without its files")
    request.files = tuple(waiting.popleft() for _ in request.named)
    return request


def _clip(number: int, do: str, about: dict, waiting: deque[int]) -> ClipRequest:
    request = ClipRequest(number, do)
    if do not in ("clip-set", "drag-start"):
        return request
    request.words, request.sensitive = _yes(about, "words"), _yes(about, "sensitive")
    request.outside = _yes(about, "outside")
    named = _list(about, "files", 0, FILES_AT_MOST - 1)
    request.named = tuple((_text(one, "name", ""), _text(one, "mime", "")) for one in named)
    count = len(named) + request.words
    if count > len(waiting):
        raise BadMessage(f"{do} came without its files")
    request.files = tuple(waiting.popleft() for _ in range(count))
    return request


def parse(line: bytes, waiting: deque[int]) -> Message | None:
    """The message in this line, with its files taken from `waiting`. None for an event we do not know."""
    if len(line) > LINE_AT_MOST:
        raise BadMessage("a line that is too long")
    try:
        about = json.loads(line.decode("utf-8"))
    except (ValueError, RecursionError) as error:
        raise BadMessage("a line that is not JSON in UTF-8") from error
    if not isinstance(about, dict):
        raise BadMessage("a line that is not an object")
    if "do" in about:
        number = _whole(about, "id", 0, SERIAL)
        do = about["do"]
        if not isinstance(do, str):
            raise BadMessage("do is not a text")
        if do == "hello":
            return Hello(number, _whole(about, "version", 1, NUMBER))
        if do == "child":
            return ChildRequest(number)
        if do == "camera":
            return CameraRequest(number)
        if do == "screen":
            return ScreenRequest(number, _one_of(about, "what", ("start", "show")))
        if do == "sound":
            return SoundRequest(number)
        if do in OUTWARD:
            return _outward(number, do, about, waiting)
        if do in CLIPS:
            return _clip(number, do, about, waiting)
        if do == "permit":
            what = about.get("what")
            if not isinstance(what, list) or not 1 <= len(what) <= len(PERMIT_KINDS):
                raise BadMessage("what is not a list of things")
            if not all(isinstance(one, str) and one in PERMIT_KINDS for one in what):
                raise BadMessage(f"what holds something that is none of {', '.join(PERMIT_KINDS)}")
            return PermitRequest(number, tuple(dict.fromkeys(what)))
        if do in FILE_REQUESTS:
            return _file_request(number, do, about)
        return UnknownRequest(number, do[:64])
    kind = about.get("ev")
    if not isinstance(kind, str):
        raise BadMessage("neither a request nor an event")
    if kind not in EVENTS:
        return None
    count = _file_count(kind, about)
    if count > len(waiting):
        raise BadMessage(f"{kind} came without its files")
    files = [waiting.popleft() for _ in range(count)]
    try:
        message = EVENTS[kind](about, files)
    except BaseException:
        for handle in files:
            os.close(handle)
        raise
    message.files = tuple(files)
    return message
