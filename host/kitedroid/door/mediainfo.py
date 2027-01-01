"""What a picture, a song or a film says about itself: size in pixels, length, title, artist, album.

Read from the file's headers alone. The files are the person's but their bytes may come from anywhere (a
download, another app), so every read is bounded and a file that makes no sense simply says nothing.
"""

import contextlib
import os
import struct
from collections.abc import Iterator

# The most that is read of any one text or table, and the most parts of one file that are looked at.
PIECE = 64 * 1024
PARTS = 256
TEXT = 200


def _at(handle: int, place: int, length: int) -> bytes:
    return os.pread(handle, length, place) if place >= 0 else b""


def _text(raw: bytes, encoding: str = "utf-8") -> str:
    found = raw.decode(encoding, errors="replace").split("\0")[0]
    return "".join(one for one in found if one.isprintable()).strip()[:TEXT]


def of(handle: int, mime: str) -> dict:
    """`handle` is a regular file open for reading."""
    told: dict = {}
    # Whatever a file that is not what it says leads to: it must not end the index of all the others. What was
    # found until then counts.
    with contextlib.suppress(Exception):
        head = _at(handle, 0, 32)
        if mime.startswith("image/"):
            _picture(handle, head, told)
        elif head[4:8] == b"ftyp":
            _mp4(handle, told)
        elif head.startswith(b"fLaC"):
            _flac(handle, told)
        elif head.startswith(b"OggS"):
            _ogg(handle, told)
        elif head.startswith(b"RIFF") and head[8:12] == b"WAVE":
            _wav(handle, told)
        elif mime == "audio/mpeg":
            _mp3(handle, told)
    return told


def _sized(told: dict, width: int, height: int) -> None:
    if 0 < width < 2**20 and 0 < height < 2**20:
        told["w"], told["h"] = width, height


def _lasting(told: dict, milliseconds: float) -> None:
    if 0 < milliseconds < 10**10:
        told["duration"] = int(milliseconds)


def _picture(handle: int, head: bytes, told: dict) -> None:
    if head.startswith(b"\x89PNG"):
        _sized(told, *struct.unpack(">II", head[16:24]))
    elif head.startswith((b"GIF87a", b"GIF89a")):
        _sized(told, *struct.unpack("<HH", head[6:10]))
    elif head.startswith(b"BM"):
        width, height = struct.unpack("<ii", head[18:26])
        _sized(told, width, abs(height))
    elif head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        if head[12:16] == b"VP8X":
            _sized(told, int.from_bytes(head[24:27], "little") + 1, int.from_bytes(head[27:30], "little") + 1)
        elif head[12:16] == b"VP8 ":
            width, height = struct.unpack("<HH", head[26:30])
            _sized(told, width & 0x3FFF, height & 0x3FFF)
        elif head[12:16] == b"VP8L":
            bits = int.from_bytes(head[21:25], "little")
            _sized(told, (bits & 0x3FFF) + 1, (bits >> 14 & 0x3FFF) + 1)
    elif head.startswith(b"\xff\xd8"):
        _jpeg(handle, told)


def _jpeg(handle: int, told: dict) -> None:
    place, turned = 2, False
    for _ in range(PARTS):
        mark = _at(handle, place, 4)
        if len(mark) < 4 or mark[0] != 0xFF:
            return
        kind, length = mark[1], int.from_bytes(mark[2:], "big")
        if kind == 0xE1:
            turned = _turned(_at(handle, place + 4, min(length, PIECE))) or turned
        if 0xC0 <= kind <= 0xCF and kind not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack(">HH", _at(handle, place + 5, 4))
            _sized(told, height if turned else width, width if turned else height)
            return
        place += 2 + length


def _turned(exif: bytes) -> bool:
    """Whether the camera was held upright, so that the picture is shown a quarter turned."""
    if not exif.startswith(b"Exif\0\0"):
        return False
    table = exif[6:]
    order = "<" if table.startswith(b"II") else ">"
    start = struct.unpack(f"{order}I", table[4:8])[0]
    count = struct.unpack(f"{order}H", table[start : start + 2])[0]
    for number in range(min(count, PARTS)):
        entry = table[start + 2 + number * 12 : start + 14 + number * 12]
        if struct.unpack(f"{order}H", entry[:2])[0] == 0x0112:
            return struct.unpack(f"{order}H", entry[8:10])[0] in (5, 6, 7, 8)
    return False


# --- songs ---

ID3 = {b"TIT2": "title", b"TPE1": "artist", b"TALB": "album", b"TRCK": "track", b"TDRC": "year"}
ID3[b"TYER"] = "year"
ID3_ENCODINGS = ("latin-1", "utf-16", "utf-16-be", "utf-8")
# Kilobits a second of MPEG layer III, version 1 and versions 2 and 2.5.
RATES = (
    (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320),
    (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160),
)
SAMPLES = (44100, 48000, 32000)


def _number(told: dict, name: str, text: str) -> None:
    digits = text[: 4 if name == "year" else TEXT].split("/")[0]
    if digits.isdecimal() and len(digits) <= 4:
        told[name] = int(digits)


def _named(told: dict, name: str, text: str) -> None:
    if name in ("track", "year"):
        _number(told, name, text)
    elif text:
        told[name] = text


def _safe(number: bytes) -> int:
    """ID3's numbers of seven bits a byte."""
    return sum((byte & 0x7F) << 7 * place for place, byte in enumerate(reversed(number)))


def _mp3(handle: int, told: dict) -> None:
    head, start = _at(handle, 0, 10), 0
    if head.startswith(b"ID3") and head[3] in (3, 4):
        start = 10 + _safe(head[6:10])
        place = 10
        for _ in range(PARTS):
            frame = _at(handle, place, 10)
            if len(frame) < 10 or not frame[0] or place >= start:
                break
            size = _safe(frame[4:8]) if head[3] == 4 else int.from_bytes(frame[4:8], "big")
            if (name := ID3.get(frame[:4])) and 0 < size <= PIECE:
                body = _at(handle, place + 10, size)
                if body[0] < len(ID3_ENCODINGS):
                    _named(told, name, _text(body[1:], ID3_ENCODINGS[body[0]]))
            place += 10 + size
    _mp3_length(handle, start, told)


def _mp3_length(handle: int, start: int, told: dict) -> None:
    sound = _at(handle, start, 4096)
    at = next((i for i in range(len(sound) - 4) if sound[i] == 0xFF and sound[i + 1] & 0xE6 == 0xE2), -1)
    if at < 0:
        return
    version = sound[at + 1] >> 3 & 3
    rate = RATES[version != 3][sound[at + 2] >> 4] if sound[at + 2] >> 4 < 15 else 0
    samples = SAMPLES[sound[at + 2] >> 2 & 3] // {3: 1, 2: 2, 0: 4}[version]
    for tag in (b"Xing", b"Info"):
        found = sound.find(tag, at, at + 64)
        if found >= 0 and sound[found + 7] & 1:
            frames = int.from_bytes(sound[found + 8 : found + 12], "big")
            _lasting(told, frames * (1152 if version == 3 else 576) * 1000 / samples)
            return
    # No count of frames: the same rate all through is taken for granted.
    _lasting(told, (os.fstat(handle).st_size - start - at) * 8 / rate)


def _comments(raw: bytes, told: dict) -> None:
    """Vorbis' comments, as FLAC, Ogg Vorbis and Opus have them."""
    names = {"title": "title", "artist": "artist", "album": "album", "tracknumber": "track", "date": "year"}
    place = 4 + int.from_bytes(raw[:4], "little")
    count = int.from_bytes(raw[place : place + 4], "little")
    place += 4
    for _ in range(min(count, PARTS)):
        length = int.from_bytes(raw[place : place + 4], "little")
        entry = raw[place + 4 : place + 4 + length]
        place += 4 + length
        if place > len(raw):
            return
        key, _, value = entry.partition(b"=")
        if name := names.get(key.decode("ascii", "replace").lower()):
            _named(told, name, _text(value))


def _flac(handle: int, told: dict) -> None:
    place = 4
    for _ in range(PARTS):
        head = _at(handle, place, 4)
        if len(head) < 4:
            return
        kind, size = head[0] & 0x7F, int.from_bytes(head[1:], "big")
        if kind == 0:
            info = int.from_bytes(_at(handle, place + 14, 8), "big")
            rate, samples = info >> 44, info & (2**36 - 1)
            _lasting(told, samples * 1000 / rate)
        elif kind == 4:
            _comments(_at(handle, place + 4, min(size, PIECE)), told)
        if head[0] & 0x80:
            return
        place += 4 + size


def _ogg(handle: int, told: dict) -> None:
    head = _at(handle, 0, PIECE)
    if (at := head.find(b"OpusHead")) >= 0:
        rate, early, marker = 48000, int.from_bytes(head[at + 10 : at + 12], "little"), b"OpusTags"
    elif (at := head.find(b"\x01vorbis")) >= 0:
        rate, early, marker = int.from_bytes(head[at + 12 : at + 16], "little"), 0, b"\x03vorbis"
    else:
        return
    if (at := head.find(marker)) >= 0:
        _comments(head[at + len(marker) :], told)
    size = os.fstat(handle).st_size
    end = _at(handle, max(0, size - PIECE), PIECE)
    if (last := end.rfind(b"OggS")) >= 0:
        _lasting(told, (int.from_bytes(end[last + 6 : last + 14], "little") - early) * 1000 / rate)


def _wav(handle: int, told: dict) -> None:
    place, each_second = 12, 0
    for _ in range(PARTS):
        head = _at(handle, place, 8)
        if len(head) < 8:
            return
        size = int.from_bytes(head[4:], "little")
        if head[:4] == b"fmt ":
            each_second = int.from_bytes(_at(handle, place + 16, 4), "little")
        elif head[:4] == b"data":
            _lasting(told, size * 1000 / each_second)
            return
        place += 8 + size + (size & 1)


# --- MP4 and its relatives ---

ATOMS = {b"\xa9nam": "title", b"\xa9ART": "artist", b"\xa9alb": "album", b"\xa9day": "year"}
HOLDERS = (b"moov", b"trak", b"udta", b"meta", b"ilst", *ATOMS, b"trkn")


def _atoms(handle: int, place: int, end: int, left: list[int]) -> Iterator[tuple[bytes, int, int]]:
    """The boxes between `place` and `end`, with where their contents begin and end."""
    while place + 8 <= end and left[0] > 0:
        left[0] -= 1
        head = _at(handle, place, 16)
        if len(head) < 8:
            return
        size, kind, start = int.from_bytes(head[:4], "big"), head[4:8], place + 8
        if size == 1:
            size, start = int.from_bytes(head[8:16], "big"), place + 16
        elif size == 0:
            size = end - place
        if size < start - place:
            return
        yield kind, start, min(place + size, end)
        place += size


def _mp4(handle: int, told: dict) -> None:
    left = [PARTS * 4]
    _walk(handle, 0, os.fstat(handle).st_size, told, b"", left)


def _walk(handle: int, place: int, end: int, told: dict, inside: bytes, left: list[int]) -> None:
    for kind, start, stop in _atoms(handle, place, end, left):
        if kind == b"mvhd":
            body = _at(handle, start, 32)
            long = body[0] == 1
            scale, length = struct.unpack(">IQ" if long else ">II", body[20:32] if long else body[12:20])
            _lasting(told, length * 1000 / scale)
        elif kind == b"tkhd":
            body = _at(handle, start, min(stop - start, 104))
            width, height = struct.unpack(">II", body[-8:])
            # A matrix that swaps the sides: filmed with the phone held upright.
            turned = body[-44:-40] == b"\0\0\0\0"
            if width and height:
                _sized(told, (height if turned else width) >> 16, (width if turned else height) >> 16)
        elif kind == b"data" and inside in ATOMS:
            _named(told, ATOMS[inside], _text(_at(handle, start + 8, min(stop - start - 8, PIECE))))
        elif kind == b"data" and inside == b"trkn":
            told["track"] = int.from_bytes(_at(handle, start + 10, 2), "big")
        elif kind in HOLDERS and inside not in ATOMS:
            # `meta` has a version and flags before its boxes.
            _walk(handle, start + (4 if kind == b"meta" else 0), stop, told, kind, left)
