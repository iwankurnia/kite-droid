"""The reader (M5.4): films and music files taken apart into tracks, samples, tags and covers.

The films are made by tests/runtime/make_films.py in the media image (tools/kd build).
"""

import ctypes
import os
import socket
import struct
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LIBRARY = ROOT / "build/bridge/libkd_media.so"
FILMS = ROOT / "build/films"
W, H, FRAMES, FPS = 160, 120, 12, 10


def load():
    lib = ctypes.CDLL(str(LIBRARY))
    lib.kd_media_in_open.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int64,
        ctypes.c_int64,
        ctypes.c_int64,
        ctypes.c_char_p,
        ctypes.c_int,
    ]
    lib.kd_media_in_open.restype = ctypes.c_void_p
    lib.kd_media_in_close.argtypes = [ctypes.c_void_p]
    lib.kd_media_in_info.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int64)]
    lib.kd_media_in_info.restype = ctypes.c_int
    lib.kd_media_in_track.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.POINTER(ctypes.c_int64),
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_int,
    ]
    lib.kd_media_in_track.restype = ctypes.c_int
    lib.kd_media_in_pick.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    lib.kd_media_in_pick.restype = ctypes.c_int
    lib.kd_media_in_seek.argtypes = [ctypes.c_void_p, ctypes.c_int64, ctypes.c_int]
    lib.kd_media_in_seek.restype = ctypes.c_int
    lib.kd_media_in_next.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int64)]
    lib.kd_media_in_next.restype = ctypes.c_int
    lib.kd_media_in_data.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
    lib.kd_media_in_data.restype = ctypes.c_int
    lib.kd_media_in_tag.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]
    lib.kd_media_in_tag.restype = ctypes.c_int
    lib.kd_media_in_cover.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
    lib.kd_media_in_cover.restype = ctypes.c_int
    lib.kd_media_in_format.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    lib.kd_media_in_format.restype = ctypes.c_int
    return lib


@pytest.fixture(scope="module")
def lib():
    if not LIBRARY.exists():
        pytest.skip("libkd_media.so is not built")
    if not FILMS.exists():
        pytest.skip("the films are not made")
    return load()


def open_path(lib, path: Path):
    why = ctypes.create_string_buffer(256)
    reader = lib.kd_media_in_open(0, str(path).encode(), 0, 0, 0, why, len(why))
    assert reader, why.value.decode()
    return reader


def info(lib, reader):
    out = (ctypes.c_int64 * 4)()
    assert lib.kd_media_in_info(reader, out) == 1
    return list(out)


def track(lib, reader, t, extra_size=65536):
    out = (ctypes.c_int64 * 10)()
    mime = ctypes.create_string_buffer(64)
    extra = ctypes.create_string_buffer(extra_size)
    assert lib.kd_media_in_track(reader, t, out, mime, len(mime), extra, extra_size) == 0
    return list(out), mime.value.decode(), extra.raw[: out[7]]


def samples(lib, reader, most=1000):
    """Every sample of the picked tracks: (track, pts, size, key, data)."""
    out = (ctypes.c_int64 * 5)()
    got = []
    while lib.kd_media_in_next(reader, out) == 1 and len(got) < most:
        data = ctypes.create_string_buffer(out[2])
        assert lib.kd_media_in_data(reader, data, out[2]) == out[2]
        got.append((out[0], out[1], out[2], out[3], data.raw))
    return got


@pytest.mark.parametrize(
    "name,vmime,amime,rate",
    [
        ("film.mp4", "video/avc", "audio/mp4a-latm", 44100),
        ("film.mkv", "video/avc", "audio/mp4a-latm", 44100),
        ("film.ts", "video/avc", "audio/mp4a-latm", 44100),
        ("film.webm", "video/x-vnd.on2.vp8", "audio/opus", 48000),
    ],
)
def test_a_film_has_its_picture_and_sound(lib, name, vmime, amime, rate):
    reader = open_path(lib, FILMS / name)
    try:
        tracks, duration, _bitrate, _start = info(lib, reader)
        assert tracks == 2, tracks
        assert duration > 800000, duration
        kinds = {}
        for t in range(tracks):
            facts, mime, extra = track(lib, reader, t)
            kinds[t] = (facts, mime, extra)
        video = next(t for t, (f, m, e) in kinds.items() if f[0] == 1)
        audio = next(t for t, (f, m, e) in kinds.items() if f[0] == 2)
        vf, got, vextra = kinds[video]
        assert got == vmime, got
        assert (vf[1], vf[2]) == (W, H), vf
        assert vf[4] == FPS * 1000, vf
        # MPEG-TS carries the picture's parameters in the stream, not beside it; VP8 needs none.
        if name in ("film.mp4", "film.mkv"):
            assert len(vextra) > 0, "no codec data for the picture"
        af, got, aextra = kinds[audio]
        assert got == amime, got
        assert af[1] == rate and af[2] == 2, af
        if name in ("film.mp4", "film.mkv"):
            assert len(aextra) >= 2, aextra
        for t in (video, audio):
            assert lib.kd_media_in_pick(reader, t, 1) == 0
        got = samples(lib, reader)
        pictures = [s for s in got if s[0] == video]
        sounds = [s for s in got if s[0] == audio]
        assert len(pictures) == FRAMES, len(pictures)
        # MPEG-TS starts its clock a little after zero.
        base = pictures[0][1]
        assert [s[1] - base for s in pictures] == [n * 1000000 // FPS for n in range(FRAMES)]
        assert [s[3] for s in pictures] == [1 if n % 4 == 0 else 0 for n in range(FRAMES)]
        assert len(sounds) >= 40, len(sounds)
        assert all(s[2] > 0 for s in got)
    finally:
        lib.kd_media_in_close(reader)


def test_a_song_has_tags_and_a_cover(lib):
    for name, mime in (
        ("music.mp3", "audio/mpeg"),
        ("music.flac", "audio/flac"),
        ("music.m4a", "audio/mp4a-latm"),
    ):
        reader = open_path(lib, FILMS / name)
        try:
            tracks, _duration, _bitrate, _start = info(lib, reader)
            assert tracks == 1, (name, tracks)
            facts, got, _extra = track(lib, reader, 0)
            assert got == mime, (name, got)
            assert facts[0] == 2, facts
            assert facts[1] == 44100 and facts[2] == 2, (name, facts)
            for tag, want in (("title", "Kite Tone"), ("artist", "Kite Test"), ("album", "Made Up")):
                out = ctypes.create_string_buffer(128)
                assert lib.kd_media_in_tag(reader, tag.encode(), out, len(out)) > 0, (name, tag)
                assert out.value.decode() == want, (name, tag, out.value)
            size = lib.kd_media_in_cover(reader, None, 0)
            assert size > 0, (name, "no cover")
            cover = ctypes.create_string_buffer(size)
            assert lib.kd_media_in_cover(reader, cover, size) == size
            assert cover.raw[:8] == b"\x89PNG\r\n\x1a\n", (name, cover.raw[:8])
            assert lib.kd_media_in_pick(reader, 0, 1) == 0
            got = samples(lib, reader, most=200)
            assert len(got) >= 8, (name, len(got))
        finally:
            lib.kd_media_in_close(reader)


@pytest.mark.parametrize(
    "name,mime,rate,channels",
    [
        ("sound.wav", "audio/raw", 44100, 2),
        ("vorbis.ogg", "audio/vorbis", 44100, 2),
        ("opus.ogg", "audio/opus", 48000, 2),
        ("mp3.mp3", "audio/mpeg", 44100, 2),
        ("flac.flac", "audio/flac", 44100, 2),
        ("aac.aac", "audio/mp4a-latm", 44100, 2),
    ],
)
def test_a_sound_file_has_its_track(lib, name, mime, rate, channels):
    reader = open_path(lib, FILMS / name)
    try:
        tracks, _duration, _bitrate, _start = info(lib, reader)
        assert tracks == 1, tracks
        facts, got, _extra = track(lib, reader, 0)
        assert got == mime, got
        assert facts[0] == 2, facts
        assert facts[1] == rate and facts[2] == channels, facts
        assert lib.kd_media_in_pick(reader, 0, 1) == 0
        got = samples(lib, reader, most=200)
        assert len(got) >= 8, len(got)
    finally:
        lib.kd_media_in_close(reader)


def test_the_vorbis_headers_are_split(lib):
    reader = open_path(lib, FILMS / "vorbis.ogg")
    try:
        facts, mime, extra = track(lib, reader, 0)
        assert mime == "audio/vorbis", mime
        a, b, c = (facts[8] >> 32) & 0xFFFF, (facts[8] >> 16) & 0xFFFF, facts[8] & 0xFFFF
        assert a == 30, facts[8]
        assert b > 0 and c > 0, facts[8]
        assert extra[:a][1:7] == b"vorbis", extra[:a]
        assert extra[a + b : a + b + 7] == b"\x05vorbis", extra[a + b : a + b + 7]
    finally:
        lib.kd_media_in_close(reader)


def test_a_song_with_a_picture_in_its_comments_still_plays(lib):
    reader = open_path(lib, FILMS / "vorbis_art.ogg")
    try:
        facts, mime, extra = track(lib, reader, 0)
        a, b, c = (facts[8] >> 32) & 0xFFFF, (facts[8] >> 16) & 0xFFFF, facts[8] & 0xFFFF
        assert mime == "audio/vorbis" and a + b + c == facts[7] < 65536, facts
        assert extra[a : a + 7] == b"\x03vorbis" and extra[a + b : a + b + 7] == b"\x05vorbis"
    finally:
        lib.kd_media_in_close(reader)


class Asked:
    """Answers the reader's questions for bytes over a socket, as media/Source.java does."""

    def __init__(self, data: bytes, end: bool = True):
        self.data, self.end, self.places = data, end, []
        self.ours, self.theirs = socket.socketpair()
        threading.Thread(target=self.answer, daemon=True).start()

    def answer(self) -> None:
        while asked := self.ours.recv(12, socket.MSG_WAITALL):
            at, most = struct.unpack("<qi", asked)
            self.places.append(at)
            if not self.end:
                at %= len(self.data)
            piece = self.data[at : at + min(most, 5000)]
            self.ours.sendall(struct.pack("<i", len(piece)) + piece)

    def open(self, lib, seekable: int):
        why = ctypes.create_string_buffer(256)
        size = len(self.data) if self.end else -1
        return lib.kd_media_in_open(2, None, self.theirs.fileno(), seekable, size, why, len(why))


def test_bytes_that_are_asked_for(lib):
    source = Asked((FILMS / "h264_far.mp4").read_bytes())
    reader = source.open(lib, 1)
    assert reader
    lib.kd_media_in_pick(reader, 0, 1)
    here = open_path(lib, FILMS / "h264_far.mp4")
    lib.kd_media_in_pick(here, 0, 1)
    assert samples(lib, reader, 20) == samples(lib, here, 20)
    lib.kd_media_in_close(here)
    lib.kd_media_in_close(reader)
    assert source.places != sorted(source.places), "it went for the index at the end and back"


def test_a_stream_without_an_end(lib):
    source = Asked((FILMS / "mp3.mp3").read_bytes(), end=False)
    reader = source.open(lib, 0)
    assert reader
    lib.kd_media_in_pick(reader, 0, 1)
    assert len(samples(lib, reader, 500)) >= 500
    assert source.places == sorted(source.places), "there is no going back"
    # Where the other side goes away, it ends.
    source.ours.shutdown(socket.SHUT_RDWR)
    assert len(samples(lib, reader, 100000)) < 100000
    lib.kd_media_in_close(reader)


@pytest.mark.parametrize("answer", [b"", b"\xff", b"\xff\xff\xff\x7f", b"\xf7\xff\xff\xff", b"\0" * 4])
def test_an_answer_that_cannot_be(lib, answer):
    ours, theirs = socket.socketpair()
    ours.sendall(answer)
    ours.shutdown(socket.SHUT_WR)
    why = ctypes.create_string_buffer(256)
    assert not lib.kd_media_in_open(2, None, theirs.fileno(), 1, 1000, why, len(why))
    assert why.value


def test_seeking_lands_on_a_key_picture(lib):
    reader = open_path(lib, FILMS / "film.mp4")
    try:
        tracks, _duration, _bitrate, _start = info(lib, reader)
        video = next(t for t in range(tracks) if track(lib, reader, t)[0][0] == 1)
        assert lib.kd_media_in_pick(reader, video, 1) == 0
        assert lib.kd_media_in_seek(reader, 500000, 0) == 0
        got = samples(lib, reader, most=20)
        first = got[0]
        assert first[0] == video
        assert first[3] == 1, "not a key picture"
        assert first[1] <= 500000, first[1]
        assert first[1] >= 300000, first[1]
        assert lib.kd_media_in_seek(reader, 500000, 1) == 0
        got = samples(lib, reader, most=20)
        assert got[0][3] == 1, "not a key picture"
        assert got[0][1] >= 500000, got[0][1]
    finally:
        lib.kd_media_in_close(reader)


def test_a_file_inside_a_file(lib, tmp_path):
    film = (FILMS / "film.mp4").read_bytes()
    wrapped = tmp_path / "wrapped.bin"
    wrapped.write_bytes(b"JUNK" * 100 + film + b"TAIL" * 100)
    fd = os.open(wrapped, os.O_RDONLY)
    try:
        why = ctypes.create_string_buffer(256)
        reader = lib.kd_media_in_open(1, None, fd, 400, len(film), why, len(why))
        assert reader, why.value.decode()
        try:
            tracks, _duration, _bitrate, _start = info(lib, reader)
            assert tracks == 2, tracks
            assert lib.kd_media_in_pick(reader, 0, 1) == 0
            got = samples(lib, reader, most=5)
            assert len(got) == 5, len(got)
        finally:
            lib.kd_media_in_close(reader)
        # The length is respected: a film cut short cannot be read to its end.
        reader = lib.kd_media_in_open(1, None, fd, 400, 1000, why, len(why))
        assert not reader, "a cut film opened"
    finally:
        os.close(fd)


def test_what_is_not_a_film_says_why(lib, tmp_path):
    junk = tmp_path / "junk.bin"
    junk.write_bytes(bytes(range(256)) * 64)
    why = ctypes.create_string_buffer(256)
    reader = lib.kd_media_in_open(0, str(junk).encode(), 0, 0, 0, why, len(why))
    assert not reader
    assert why.value, "no reason given"
    reader = lib.kd_media_in_open(0, str(tmp_path / "missing.mp4").encode(), 0, 0, 0, why, len(why))
    assert not reader
    assert b"cannot open" in why.value, why.value
