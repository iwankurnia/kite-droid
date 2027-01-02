"""The five fuzz targets: what reads something that comes from an app or a package, on the desktop's side.

What runs inside the box, such as the decoders of films, is not among them: a fault there gives an app nothing
that it does not have.
"""

import contextlib
import fcntl
import io
import json
import os
import random
import signal
import socket
import struct
import tempfile
import warnings
import zipfile
import zlib
from collections.abc import Callable, Iterator
from pathlib import Path

from fuzzing import Failed, Target
from gi.repository import GLib
from kitedroid import bundles, inspected, messages
from kitedroid.connection import Connection
from kitedroid.door import beneath, files, mediainfo, thumbnails
from kitedroid.paths import Problem
from mutate import changed, damaged

Made = contextlib.AbstractContextManager[Target]

# --- what an app sends ---

AB24 = messages.FOURCC["AB24"]
PIECE = 32 * 1024
_PLACED = {"layer": 1, "buf": 0, "x": 0, "y": 0, "w": 4, "h": 4, "dim": 0, "crop": [0, 0, 4, 4]}
_BUTTON = {"label": "Reply", "screen": True, "reply": True, "blob": "x"}
_PICTURE = {"width": 4, "height": 4}
EVENTS = (
    {"ev": "shm", "layer": 1, "buf": 0, "w": 4, "h": 4, "fourcc": AB24, "stride": 16},
    {
        "ev": "buffer", "layer": 1, "buf": 0, "w": 4, "h": 4, "fourcc": AB24, "modifier": 0,
        "planes": [{"offset": 0, "stride": 16}, {"offset": 64, "stride": 16}],
    },
    {"ev": "present", "layers": [_PLACED, {**_PLACED, "layer": 2}], "seq": 1, "fences": 1},
    {"ev": "unbuffer", "layer": 1, "buf": 0},
    {"ev": "title", "text": "Notes", "colour": 255},
    {"ev": "cursor", "name": "text"},
    {"ev": "text-input", "on": True, "x": 1, "y": 2, "h": 3, "kind": "text"},
    {"ev": "background"},
    {"ev": "pong", "n": 1},
    {"ev": "saved", "n": 1},
    {"ev": "service", "on": True, "microphone": False},
    {"ev": "empty"},
    {"ev": "ready"},
    {
        "ev": "media", "on": True, "title": "a", "artist": "b", "album": "c", "state": "playing",
        "duration": 1, "position": 1, "speed": 100, "can": ["play", "seek"], **_PICTURE,
    },
    {
        "ev": "notify", "key": "1", "title": "a", "text": "b", "channel": "c", "channel_name": "d",
        "group": "e", "quiet": False, "progress": 5, "buttons": [_BUTTON], "blob": "x", **_PICTURE,
    },
    {"ev": "unnotify", "key": "1"},
    {"ev": "alarm", "token": "a", "at": 1, "wall": True, "window": -1, "every": 0, "live": False},
    {"ev": "job", "token": "a", "delay": 1, "network": "any", "charging": True, "backoff": 1},
    {"ev": "unschedule", "token": "", "jobs": True},
    {"ev": "job_done", "token": "a", "again": True},
    {"ev": "not-known"},
)  # fmt: skip
_NAMED = {"name": "a.txt", "mime": "text/plain"}
REQUESTS = (
    {"do": "hello", "version": 1},
    *({"do": do} for do in ("child", "camera", "sound", "kept", "clip-get", "not-known")),
    {"do": "open-uri", "uri": "https://example.org/"},
    {"do": "open-file", **_NAMED},
    {"do": "share", "text": "a", "subject": "b", "files": [_NAMED, _NAMED]},
    {"do": "clip-set", "words": True, "sensitive": True, "files": [_NAMED]},
    {"do": "drag-start", "words": True, "outside": True, "files": [_NAMED]},
    {"do": "permit", "what": ["pictures", "camera"]},
    {"do": "pick", "kind": "save", "many": True, "name": "a", "mimes": ["text/*", "image/png"]},
    {"do": "open", "key": "k", "rel": "a/b", "mode": "rw"},
    {"do": "list", "key": "k", "rel": "a", "from": 1},
    {"do": "make", "key": "k", "rel": "a", "name": "b", "dir": True},
    {"do": "rename", "key": "k", "rel": "a", "name": "b"},
    {"do": "keep", "key": "k", "off": True},
    {"do": "media", "from": 1},
)
SAMPLES = (*EVENTS, *({"id": 1, **one} for one in REQUESTS))


def _a_file(source: random.Random) -> int:
    kind = source.randrange(6)
    if kind == 0:
        return os.open("/dev/null", os.O_RDONLY)
    if kind == 1:
        reading, writing = os.pipe()
        os.close(writing)
        return reading
    if kind == 2:
        return os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    handle = os.memfd_create("fuzz", os.MFD_ALLOW_SEALING)
    os.ftruncate(handle, source.choice((0, 63, 64, 128, 4096, 1 << 20)))
    if source.random() < 0.8:
        fcntl.fcntl(handle, 1033, messages.F_SEAL_SHRINK)  # F_ADD_SEALS
    return handle


def _line(source: random.Random) -> bytes:
    about = changed(source, source.choice(SAMPLES))
    line = json.dumps(about).encode()
    if source.random() < 0.2:
        line = damaged(source, line)
    if source.random() < 0.01:
        line = b"[" * source.choice((500, 30_000))
    return line


@contextlib.contextmanager
def message_reader() -> Iterator[Target]:
    """Lines with files through a real socket, in pieces. Each piece is read before the next is sent, so that
    at most sixteen files are ever on their way."""
    passed = 0
    loop = GLib.MainContext.default()

    def case(source: random.Random) -> None:
        nonlocal passed
        ended: list[str] = []
        ours, theirs = socket.socketpair()

        def take(message: messages.Message) -> None:
            nonlocal passed
            passed += 1
            for handle in message.files:
                os.fstat(handle)
            message.close()

        link = Connection(ours, take, ended.append)
        try:
            for _ in range(source.randint(1, 6)):
                count = min(source.choice((0, 0, 1, 1, 2, 3, 16)), messages.FILES_AT_MOST)
                given = [_a_file(source) for _ in range(count)]
                # A line may be sent in pieces, and has to be where the socket could not hold it.
                line = _line(source) + b"\n"
                size = source.randint(1, 200) if source.random() < 0.1 else PIECE
                pieces = [line[at : at + size] for at in range(0, len(line), size)]
                try:
                    for number, piece in enumerate(pieces):
                        if not ended:
                            socket.send_fds(theirs, [piece], given if number == 0 else [])
                            while loop.iteration(False):
                                pass
                finally:
                    for handle in given:
                        os.close(handle)
                if ended:
                    break
        finally:
            link.close("the end of the case")
            theirs.close()
        if ended[0].startswith("fault"):
            raise Failed(f"a fault of ours, and no refusal: {ended[0]}")

    def finish() -> None:
        if not passed:
            raise Failed("no message ever passed: the samples are out of date")

    yield Target(case, finish)


# --- what the check of a package says ---

_DIGEST = "a" * 64
_PART = {
    "package": "org.example.app", "version_code": 1, "split": None, "signers": [_DIGEST],
    "past_signers": [_DIGEST], "debug_key": False, "abis": ["x86_64"],
}  # fmt: skip
_APP = {
    "label": "Example", "labels": {"de-DE": "Beispiel"}, "category": 1, "splash": 1, "version_name": "1.0",
    "min_sdk": 30, "target_sdk": 35, "permissions": ["android.permission.CAMERA"], "features": ["a.b"],
    "opens": ["image/*"], "edits": ["text/plain"], "sends": ["*/*"], "sends_many": [], "links": ["http"],
}  # fmt: skip
SAID = {"runtime_sdk": 37, "parts": [_PART, {**_PART, "split": "config.de"}], "app": _APP}


def _png() -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    head = struct.pack(">IIBBBBB", 4, 4, 8, 6, 0, 0, 0)
    words = chunk(b"tEXt", b"Thumb::URI\0file:///somewhere/secret")
    picture = chunk(b"IHDR", head) + words + chunk(b"IDAT", zlib.compress(bytes(68))) + chunk(b"IEND", b"")
    return b"\x89PNG\r\n\x1a\n" + picture


@contextlib.contextmanager
def package_inspection() -> Iterator[Target]:
    passed = 0

    def case(source: random.Random) -> None:
        nonlocal passed
        said = changed(source, SAID if source.random() < 0.95 else {"error": "no manifest"})
        output = b"some log line\n" + inspected.MARK + json.dumps(said).encode() + b"\n"
        if source.random() < 0.2:
            output = damaged(source, output)
        with contextlib.suppress(Problem):
            checked = inspected.check(inspected.answer(output), 2)
            passed += 1
            for part in checked.parts:
                if "/" in part.package or ".." in part.package or not part.signers:
                    raise Failed(f"passed as a package: {part}")
            if checked.app and not (checked.app.label + checked.app.version_name).isprintable():
                raise Failed(f"passed as fit to show: {checked.app.label!r}")
        with contextlib.suppress(Problem):
            inspected.check_icon(damaged(source, PNG))

    def finish() -> None:
        if not passed:
            raise Failed("nothing ever passed: the sample is out of date")

    yield Target(case, finish)


PNG = _png()

# --- bundles ---

UNPACKED_AT_MOST = 256 * 1024
ZIP_NAMES = ("base.apk", "config.de.apk", "a/b.apk", "../x.apk", "/x.apk", "icon.png", "x\\y.apk")


@contextlib.contextmanager
def bundle_reader() -> Iterator[Target]:
    passed = 0

    def zipped(source: random.Random) -> bytes:
        held = io.BytesIO()
        # Two of one name are wanted here.
        with warnings.catch_warnings(), zipfile.ZipFile(held, "w") as made:
            warnings.simplefilter("ignore")
            for _ in range(source.randint(1, 4)):
                name = source.choice(ZIP_NAMES)
                entry = zipfile.ZipInfo(name)
                entry.compress_type = source.choice((0, 0, 8, 8, 8, 12, 14))
                entry.external_attr = source.choice((0, 0, 0, 0o120777 << 16))
                # The last unpacks to far more than it is.
                content = source.choice((b"", b"one", source.randbytes(3000), bytes(UNPACKED_AT_MOST + 1)))
                made.writestr(entry, content)
        return held.getvalue()

    with tempfile.TemporaryDirectory() as top:
        file = Path(top, "a.apks")

        def case(source: random.Random) -> None:
            nonlocal passed
            data = zipped(source)
            file.write_bytes(damaged(source, data) if source.random() < 0.8 else data)
            with tempfile.TemporaryDirectory(dir=top) as into:
                with contextlib.suppress(Problem):
                    bundles.is_package(file)
                    made = bundles.unpack(file, Path(into), UNPACKED_AT_MOST)
                    passed += 1
                    if [one.name for one in made] != [f"{n}.apk" for n in range(len(made))]:
                        raise Failed(f"files with names of their own: {made}")
                size = sum(one.stat().st_size for one in Path(into).iterdir())
                if size > UNPACKED_AT_MOST:
                    raise Failed(f"unpacked to {size} bytes")
            if sorted(os.listdir(top)) != ["a.apks"]:
                raise Failed(f"wrote beside its folder: {os.listdir(top)}")

        def finish() -> None:
            if not passed:
                raise Failed("no bundle ever passed")

        yield Target(case, finish)


# --- the readers of pictures, songs and films ---


def _box(kind: bytes, *inner: bytes) -> bytes:
    data = b"".join(inner)
    return struct.pack(">I", 8 + len(data)) + kind + data


def _comments() -> bytes:
    given = [b"TITLE=a", b"ARTIST=b", b"TRACKNUMBER=3"]
    return struct.pack("<II", 0, 3) + b"".join(struct.pack("<I", len(c)) + c for c in given)


def media() -> list[tuple[str, bytes]]:
    mvhd = _box(b"mvhd", struct.pack(">IIIII", 0, 0, 0, 1000, 5000), bytes(80))
    tkhd = _box(b"tkhd", bytes(76), struct.pack(">II", 640 << 16, 480 << 16))
    name = _box(b"ilst", _box(b"\xa9nam", _box(b"data", bytes(8), b"a song")))
    udta = _box(b"udta", _box(b"meta", bytes(4), name))
    exif = b"Exif\0\0II*\0\x08\0\0\0\x01\0\x12\x01\x03\0\x01\0\0\0\x06\0\0\0"
    jpeg = b"\xff\xd8\xff\xe1" + struct.pack(">H", 2 + len(exif)) + exif
    jpeg += b"\xff\xc0\0\x11\x08" + struct.pack(">HH", 48, 64) + bytes(12)
    id3 = b"TIT2" + struct.pack(">I", 7) + b"\0\0\0a song"
    id3 += b"TPE1" + struct.pack(">I", 7) + b"\0\0\x01\xff\xfea\0b\0"
    mp3 = b"ID3\x03\0\0\0\0\0" + bytes([len(id3)]) + id3 + b"\xff\xfb\x90\0" + bytes(400)
    info = bytes(10) + (44100 << 44 | 1 << 41 | 15 << 36 | 441000).to_bytes(8, "big") + bytes(16)
    flac = b"fLaC\0" + len(info).to_bytes(3, "big") + info
    flac += b"\x84" + len(_comments()).to_bytes(3, "big") + _comments()
    ogg = b"OggS" + bytes(24) + b"OpusHead\x01\x02" + bytes(9) + b"OpusTags" + _comments()
    ogg += b"OggS\0\0" + struct.pack("<Q", 480000) + bytes(16)
    sound = b"fmt " + struct.pack("<IHHIIHH", 16, 1, 2, 44100, 176400, 4, 16)
    wav = b"RIFF" + bytes(4) + b"WAVE" + sound + b"data" + struct.pack("<I", 176400) + bytes(64)
    return [
        ("video/mp4", _box(b"ftyp", b"isom", bytes(4)) + _box(b"moov", mvhd, _box(b"trak", tkhd), udta)),
        ("image/jpeg", jpeg),
        ("image/png", PNG),
        ("image/gif", b"GIF89a" + struct.pack("<HH", 4, 4) + bytes(32)),
        ("image/bmp", b"BM" + bytes(16) + struct.pack("<ii", 4, -4) + bytes(32)),
        ("image/webp", b"RIFF" + bytes(4) + b"WEBPVP8X" + bytes(8) + b"\x03\0\0\x03\0\0" + bytes(32)),
        ("audio/mpeg", mp3),
        ("audio/flac", flac),
        ("audio/ogg", ogg),
        ("audio/wav", wav),
    ]


@contextlib.contextmanager
def decoders() -> Iterator[Target]:
    samples = media()
    held = os.memfd_create("fuzz")
    kinds = {"w": int, "h": int, "duration": int, "track": int, "year": int}
    kinds |= {"title": str, "artist": str, "album": str}
    told_of = set()

    def case(source: random.Random) -> None:
        mime, data = source.choice(samples)
        data = damaged(source, data)
        os.ftruncate(held, 0)
        os.pwrite(held, data, 0)
        for name, value in mediainfo.of(held, mime).items():
            told_of.add(mime)
            if type(value) is not kinds[name] or value is int and not 0 <= value < 2**53:
                raise Failed(f"{name} is {value!r}")
            if kinds[name] is str and not (value.isprintable() and len(value) <= mediainfo.TEXT):
                raise Failed(f"{name} is {value!r}")
        with contextlib.suppress(OSError):
            # The path of the person's file stands in a part of its own. Nothing but pictures' parts is kept.
            picture = thumbnails.without_words(damaged(source, PNG))
            at = 8
            while at < len(picture):
                if picture[at + 4 : at + 8] not in thumbnails.DRAWN:
                    raise Failed(f"kept a part {picture[at + 4 : at + 8]!r}")
                at += 12 + int.from_bytes(picture[at : at + 4], "big")

    def finish() -> None:
        if missing := {mime for mime, _ in samples} - told_of:
            raise Failed(f"nothing was ever read of {missing}: those samples are wrong")

    try:
        yield Target(case, finish)
    finally:
        os.close(held)


# --- paths, while somebody changes what they lead to ---

SECRET, OURS = b"secret", b"ours"
NAMES = ("a", "b", "file", "new", "..", ".", "")


def _swap(top: str, source: random.Random) -> None:
    """One change, as an app makes it with a folder it may write: folders become links out, and folders again.
    Each link is made beside its place and moved over it, so that no moment is without one of the two."""
    place = source.choice(("a", "a/b", "a/b/file", "new"))
    # Through a link it would change what lies outside: first that link becomes the folder again.
    for above in ("a", "a/b"):
        if place.startswith(f"{above}/") and os.path.islink(os.path.join(top, "picked", above)):
            place = above
            break
    target = os.path.join(top, "picked", place)
    spare = os.path.join(top, "picked", f".spare-{source.randrange(4)}")
    outside = os.path.join(top, "outside", place)
    with contextlib.suppress(OSError):
        if os.path.islink(target):
            os.unlink(target)
            os.rename(f"{target}.kept", target)
        elif source.random() < 0.3:
            # A folder moved while ".." is walked from inside it.
            os.rename(target, spare)
            os.rename(spare, target)
        else:
            os.symlink(source.choice((outside, os.path.relpath(outside, os.path.dirname(target)))), spare)
            os.rename(target, f"{target}.kept")
            os.rename(spare, target)


def _listed(folder: str) -> list[tuple[str, int]]:
    return sorted(
        (os.path.join(place, name), os.stat(os.path.join(place, name)).st_size)
        for place, folders, names in os.walk(folder)
        for name in (*folders, *names)
    )


@contextlib.contextmanager
def paths() -> Iterator[Target]:
    """Another process changes folders to links and back without a pause. Whatever is opened or made through
    door/ has to be of the picked folder; a plain `open` beside it shows that the way out is really there."""
    with tempfile.TemporaryDirectory() as top:
        picked, outside = f"{top}/picked", f"{top}/outside"
        for folder, content in ((picked, OURS), (outside, SECRET)):
            os.makedirs(f"{folder}/a/b")
            Path(folder, "a/b/file").write_bytes(content)
        Path(picked, "new").write_bytes(OURS)
        before = _listed(outside)
        foreign = {os.stat(f"{outside}/{place}").st_ino for place in ("", "a", "a/b", "a/b/file")}
        parent = os.getpid()
        changer = os.fork()
        if changer == 0:
            source = random.Random(1)
            # Ends by itself, should its parent be killed.
            while os.getppid() == parent:
                _swap(top, source)
            os._exit(0)
        held = os.open(picked, os.O_PATH | os.O_DIRECTORY)
        seen = {"ours": 0, "refused": 0, "way out": 0}

        def look(opening: Callable[[], int], what: str) -> None:
            try:
                handle = opening()
            except OSError:
                seen["refused"] += 1
                return
            try:
                if os.fstat(handle).st_ino in foreign:
                    raise Failed(f"{what} led out")
                seen["ours"] += 1
            finally:
                os.close(handle)

        def case(source: random.Random) -> None:
            rel = "/".join(source.choice(NAMES) for _ in range(source.randint(1, 6))).lstrip("/")
            rel = source.choice((rel, "a/b/file", "a/b", "a/../a/b/file"))
            flags = source.choice((os.O_RDONLY, os.O_PATH)) | os.O_NONBLOCK
            look(lambda: beneath.below(held, rel, flags), f"below {rel!r}")
            place = source.choice(("a", "a/b", "a/b/file", "new"))
            look(lambda: beneath.exactly(f"{picked}/{place}", flags), f"exactly {place!r}")
            # Saving: the file that is made may not be made outside.
            with contextlib.suppress(OSError):
                files.Files._create(None, f"{picked}/a/b/made")
            with contextlib.suppress(OSError):
                handle = os.open(f"{picked}/a/b/file", os.O_RDONLY)
                seen["way out"] += os.fstat(handle).st_ino in foreign
                os.close(handle)
            if _listed(outside) != before:
                raise Failed(f"something outside is another: {_listed(outside)}")

        def finish() -> None:
            if not all(seen.values()):
                raise Failed(f"the two never met: {seen}")

        try:
            yield Target(case, finish)
        finally:
            os.kill(changer, signal.SIGKILL)
            os.waitpid(changer, 0)
            os.close(held)


ALL: dict[str, Callable[[], Made]] = {
    "messages": message_reader,
    "inspection": package_inspection,
    "bundles": bundle_reader,
    "decoders": decoders,
    "paths": paths,
}
