"""The encoders and the muxer (M5.6): a made-up tone recorded as Opus and AAC, a made-up film recorded as
H.264 on the chip, the files they make read back by our own reader and decoder, and the same through
Android's MediaCodec, MediaMuxer and MediaRecorder (tests/runtime/java/EncodeTest.java)."""

import ctypes
import itertools
import math
import os
import struct
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LIBRARY = ROOT / "build/bridge/libkd_media.so"
FILMS = ROOT / "build/films"
RATE = 48000
W, H, FRAMES, FPS, BARS, BAR_W, BAR_Y = 160, 120, 12, 10, 8, 16, 50


def load():
    lib = ctypes.CDLL(str(LIBRARY))
    lib.kd_media_encode_chip.argtypes = [ctypes.c_char_p]
    lib.kd_media_encode_chip.restype = ctypes.c_int
    lib.kd_media_encoders.argtypes = [ctypes.c_char_p, ctypes.c_int]
    lib.kd_media_encoders.restype = ctypes.c_int
    lib.kd_media_enc_open.argtypes = [
        ctypes.c_char_p,
        ctypes.POINTER(ctypes.c_int64),
        ctypes.c_char_p,
        ctypes.c_int,
    ]
    lib.kd_media_enc_open.restype = ctypes.c_void_p
    lib.kd_media_enc_close.argtypes = [ctypes.c_void_p]
    lib.kd_media_enc_start.argtypes = [ctypes.c_void_p]
    lib.kd_media_enc_start.restype = ctypes.c_int
    lib.kd_media_enc_send.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_int64,
        ctypes.c_int,
    ]
    lib.kd_media_enc_send.restype = ctypes.c_int
    lib.kd_media_enc_get.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_int64),
        ctypes.c_void_p,
        ctypes.c_int,
    ]
    lib.kd_media_enc_get.restype = ctypes.c_int
    lib.kd_media_enc_extra.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
    lib.kd_media_enc_extra.restype = ctypes.c_int
    lib.kd_media_mux_open.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
    lib.kd_media_mux_open.restype = ctypes.c_void_p
    lib.kd_media_mux_close.argtypes = [ctypes.c_void_p]
    lib.kd_media_mux_track.argtypes = [
        ctypes.c_void_p,
        ctypes.c_char_p,
        ctypes.POINTER(ctypes.c_int64),
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
    ]
    lib.kd_media_mux_track.restype = ctypes.c_int
    lib.kd_media_mux_start.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    lib.kd_media_mux_start.restype = ctypes.c_int
    lib.kd_media_mux_write.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_int64,
        ctypes.c_int,
    ]
    lib.kd_media_mux_write.restype = ctypes.c_int
    lib.kd_media_mux_stop.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    lib.kd_media_mux_stop.restype = ctypes.c_int
    # The reader and the decoders, to read the files back.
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
    lib.kd_media_in_next.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int64)]
    lib.kd_media_in_next.restype = ctypes.c_int
    lib.kd_media_in_data.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
    lib.kd_media_in_data.restype = ctypes.c_int
    lib.kd_media_open.argtypes = [
        ctypes.c_char_p,
        ctypes.POINTER(ctypes.c_int64),
        ctypes.c_char_p,
        ctypes.c_int,
    ]
    lib.kd_media_open.restype = ctypes.c_void_p
    lib.kd_media_close.argtypes = [ctypes.c_void_p]
    lib.kd_media_start.argtypes = [ctypes.c_void_p]
    lib.kd_media_start.restype = ctypes.c_int
    lib.kd_media_send.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_int64,
        ctypes.c_int,
    ]
    lib.kd_media_send.restype = ctypes.c_int
    lib.kd_media_get.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int64)]
    lib.kd_media_get.restype = ctypes.c_void_p
    lib.kd_media_free_frame.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    lib.kd_media_sound.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
    lib.kd_media_sound.restype = ctypes.c_int
    lib.kd_media_copy.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
    ]
    lib.kd_media_copy.restype = ctypes.c_int
    return lib


@pytest.fixture(scope="module")
def lib():
    if not LIBRARY.exists():
        pytest.skip("libkd_media.so is not built")
    return load()


def tone_pcm(seconds, rate=RATE, channels=1):
    n = int(seconds * rate)
    pcm = bytearray(n * channels * 2)
    for i in range(n):
        v = int(math.sin(2 * math.pi * 440 * i / rate) * 12000)
        for c in range(channels):
            struct.pack_into("<h", pcm, (i * channels + c) * 2, v)
    return bytes(pcm)


def bars_nv12(n, w=W, h=H):
    """One picture of the made-up film: eight bars across the top, black or white, spelling n."""
    y = bytearray([16]) * (w * h)
    for i in range(BARS):
        value = 235 if (n >> i) & 1 else 16
        for row in range(BAR_Y, BAR_Y + 20):
            for col in range(i * BAR_W, (i + 1) * BAR_W):
                y[row * w + col] = value
    return bytes(y) + bytes([128]) * (w * h // 2)


def code_of_nv12(data, w=W, h=H):
    code = 0
    for i in range(BARS):
        x = i * BAR_W + BAR_W // 2
        if data[BAR_Y * w + x] > 128:
            code |= 1 << i
    return code


def enc_open(lib, mime, opts):
    o = (ctypes.c_int64 * 7)(*opts)
    why = ctypes.create_string_buffer(256)
    e = lib.kd_media_enc_open(mime.encode(), o, why, len(why))
    assert e, why.value.decode()
    return e


def enc_extra(lib, e):
    out = ctypes.create_string_buffer(4096)
    n = lib.kd_media_enc_extra(e, out, len(out))
    return out.raw[: max(0, n)]


def enc_get(lib, e, room=1 << 21):
    info = (ctypes.c_int64 * 8)()
    out = ctypes.create_string_buffer(room)
    n = lib.kd_media_enc_get(e, info, out, room)
    return n, list(info), out.raw[: max(0, n)]


def mux_open(lib, path, fmt):
    why = ctypes.create_string_buffer(256)
    m = lib.kd_media_mux_open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644), fmt, why, len(why))
    assert m, why.value.decode()
    return m


def mux_track(lib, m, mime, opts, extra=b""):
    o = (ctypes.c_int64 * 4)(*opts)
    keep = ctypes.create_string_buffer(extra, len(extra)) if extra else None
    why = ctypes.create_string_buffer(256)
    t = lib.kd_media_mux_track(m, mime.encode(), o, keep, len(extra), why, len(why))
    assert t >= 0, why.value.decode()
    return t, keep


def mux_start(lib, m):
    why = ctypes.create_string_buffer(256)
    assert lib.kd_media_mux_start(m, why, len(why)) == 0, why.value.decode()


def mux_write(lib, m, t, data, pts, key=0):
    keep = ctypes.create_string_buffer(data, len(data)) if data else None
    assert lib.kd_media_mux_write(m, t, keep, len(data), pts, key) == 0


def mux_stop(lib, m):
    why = ctypes.create_string_buffer(256)
    assert lib.kd_media_mux_stop(m, why, len(why)) == 0, why.value.decode()


def drain_into(lib, e, m, t):
    while True:
        n, info, data = enc_get(lib, e)
        if n < 0:
            raise AssertionError(f"the encoder's packet is too big: {info}")
        if info[0] == 1:
            return
        if info[0] == 2:
            return
        if info[0] == 3:
            raise AssertionError("the encoder broke")
        mux_write(lib, m, t, data, info[1], info[2] & 1)


def encode_tone(lib, path, mime, fmt, rate=RATE, channels=1, seconds=1.0):
    e = enc_open(lib, mime, [rate, channels, 64000, 0, 0, 0, 0])
    try:
        assert lib.kd_media_enc_start(e) == 0
        extra = enc_extra(lib, e)
        m = mux_open(lib, path, fmt)
        try:
            t, _keep = mux_track(lib, m, mime, [rate, channels, 0, 64000], extra)
            mux_start(lib, m)
            pcm = tone_pcm(seconds, rate, channels)
            chunk = rate // 50 * channels * 2
            pts = 0
            for at in range(0, len(pcm), chunk):
                piece = pcm[at : at + chunk]
                keep = ctypes.create_string_buffer(piece, len(piece))
                assert lib.kd_media_enc_send(e, keep, len(piece), pts, 0) == 0
                pts += len(piece) // (channels * 2) * 1000000 // rate
                drain_into(lib, e, m, t)
            assert lib.kd_media_enc_send(e, None, 0, pts, 1) == 0
            drain_into(lib, e, m, t)
            mux_stop(lib, m)
        finally:
            lib.kd_media_mux_close(m)
    finally:
        lib.kd_media_enc_close(e)


def encode_film(lib, path, fmt, frames, w=W, h=H, fps=FPS):
    e = enc_open(lib, "video/avc", [w, h, 400000, fps, 1, fps, 0])
    try:
        assert lib.kd_media_enc_start(e) == 0
        extra = enc_extra(lib, e)
        assert extra, "no codec data for the picture"
        m = mux_open(lib, path, fmt)
        try:
            t, _keep = mux_track(lib, m, "video/avc", [w, h, 0, 400000], extra)
            mux_start(lib, m)
            for n in range(frames):
                data = bars_nv12(n, w, h)
                keep = ctypes.create_string_buffer(data, len(data))
                assert lib.kd_media_enc_send(e, keep, len(data), n * 1000000 // fps, 0) == 0
                drain_into(lib, e, m, t)
            assert lib.kd_media_enc_send(e, None, 0, frames * 1000000 // fps, 1) == 0
            drain_into(lib, e, m, t)
            mux_stop(lib, m)
        finally:
            lib.kd_media_mux_close(m)
    finally:
        lib.kd_media_enc_close(e)


# --- reading the files back ---


def open_reader(lib, path):
    why = ctypes.create_string_buffer(256)
    r = lib.kd_media_in_open(0, str(path).encode(), 0, 0, 0, why, len(why))
    assert r, why.value.decode()
    return r


def reader_tracks(lib, r):
    info = (ctypes.c_int64 * 4)()
    assert lib.kd_media_in_info(r, info) == 1
    out = []
    for t in range(info[0]):
        f = (ctypes.c_int64 * 10)()
        mime = ctypes.create_string_buffer(64)
        extra = ctypes.create_string_buffer(65536)
        assert lib.kd_media_in_track(r, t, f, mime, len(mime), extra, len(extra)) == 0
        out.append((list(f), mime.value.decode(), extra.raw[: f[7]]))
    return out, info[1]


def reader_samples(lib, r, most=100000):
    out = []
    info = (ctypes.c_int64 * 5)()
    while len(out) < most:
        if lib.kd_media_in_next(r, info) != 1:
            break
        data = ctypes.create_string_buffer(info[2])
        lib.kd_media_in_data(r, data, info[2])
        out.append((info[0], info[1], info[2], info[3], info[4], data.raw))
    return out


def decode_sound(lib, mime, extra, rate, channels, packets):
    keep = ctypes.create_string_buffer(extra, len(extra)) if extra else None
    opts = (ctypes.c_int64 * 6)(ctypes.addressof(keep) if keep else 0, len(extra), rate, channels, 0, 2)
    why = ctypes.create_string_buffer(256)
    dec = lib.kd_media_open(mime.encode(), opts, why, len(why))
    assert dec, why.value.decode()
    try:
        assert lib.kd_media_start(dec) == 0
        info = (ctypes.c_int64 * 10)()
        out = ctypes.create_string_buffer(1 << 16)
        samples = []
        got_rate = 0
        for data, pts, end in [*packets, (b"", 0, 1)]:
            buf = ctypes.create_string_buffer(data, len(data)) if data else None
            assert lib.kd_media_send(dec, buf, len(data), pts, end) == 0
            while True:
                f = lib.kd_media_get(dec, info)
                if not f:
                    break
                n = lib.kd_media_sound(dec, f, out, len(out))
                got_rate = info[2]
                samples.extend(struct.unpack(f"<{n // 2}h", out.raw[:n]))
                lib.kd_media_free_frame(dec, f)
        return got_rate, samples
    finally:
        lib.kd_media_close(dec)


def decode_pictures(lib, mime, extra, w, h, packets, chip=0):
    keep = ctypes.create_string_buffer(extra, len(extra)) if extra else None
    opts = (ctypes.c_int64 * 6)(ctypes.addressof(keep) if keep else 0, len(extra), w, h, chip, 2)
    why = ctypes.create_string_buffer(256)
    dec = lib.kd_media_open(mime.encode(), opts, why, len(why))
    assert dec, why.value.decode()
    try:
        assert lib.kd_media_start(dec) == 0
        info = (ctypes.c_int64 * 10)()
        out = ctypes.create_string_buffer(w * h * 3 // 2)
        got = []
        for data, pts, end in [*packets, (b"", 0, 1)]:
            buf = ctypes.create_string_buffer(data, len(data)) if data else None
            assert lib.kd_media_send(dec, buf, len(data), pts, end) == 0
            while True:
                f = lib.kd_media_get(dec, info)
                if not f:
                    break
                assert lib.kd_media_copy(dec, f, out, w, h, 0) == 0
                got.append((info[1], code_of_nv12(out.raw, w, h)))
                lib.kd_media_free_frame(dec, f)
        return got
    finally:
        lib.kd_media_close(dec)


# --- the tests ---


def test_the_encoders_we_have(lib):
    out = ctypes.create_string_buffer(256)
    n = lib.kd_media_encoders(out, len(out))
    mimes = out.raw[:n].decode().split()
    assert "audio/opus" in mimes and "audio/mp4a-latm" in mimes, mimes
    if lib.kd_media_encode_chip(b"video/avc"):
        assert "video/avc" in mimes, mimes
    else:
        assert "video/avc" not in mimes, mimes


@pytest.mark.parametrize(
    "mime,fmt,ext,rate,channels",
    [
        ("audio/opus", 4, "ogg", 48000, 1),
        ("audio/opus", 1, "webm", 48000, 1),
        ("audio/opus", 0, "mp4", 48000, 1),
        ("audio/mp4a-latm", 0, "m4a", 44100, 2),
    ],
    ids=["opus-ogg", "opus-webm", "opus-mp4", "aac-mp4"],
)
def test_a_tone_is_recorded_and_read_back(lib, tmp_path, mime, fmt, ext, rate, channels):
    path = tmp_path / f"tone.{ext}"
    encode_tone(lib, path, mime, fmt, rate, channels)
    r = open_reader(lib, path)
    try:
        tracks, duration = reader_tracks(lib, r)
        assert len(tracks) == 1, tracks
        facts, got, extra = tracks[0]
        assert got == mime, got
        assert facts[0] == 2 and facts[1] == rate and facts[2] == channels, facts
        assert abs(duration - 1_000_000) < 200_000, duration
        assert lib.kd_media_in_pick(r, 0, 1) == 0
        packets = [(s[5], s[1], 0) for s in reader_samples(lib, r)]
        assert len(packets) >= 20, len(packets)
    finally:
        lib.kd_media_in_close(r)
    got_rate, samples = decode_sound(lib, mime, extra, rate, channels, packets)
    assert got_rate == rate, got_rate
    frames = len(samples) // channels
    assert abs(frames - rate) < rate // 5, frames
    left = samples[0::channels]
    rms = math.sqrt(sum(v * v for v in left) / len(left))
    assert rms > 2000, rms
    middle = left[len(left) // 10 : -len(left) // 10]
    crossings = sum(1 for a, b in itertools.pairwise(middle) if (a < 0) != (b < 0))
    hz = crossings / 2 * got_rate / len(middle)
    assert abs(hz - 440) < 20, hz


def test_no_encoder_without_a_chip(lib):
    why = ctypes.create_string_buffer(256)
    opts = (ctypes.c_int64 * 7)(W, H, 0, FPS, 0, 0, 0)
    e = lib.kd_media_enc_open(b"video/avc", opts, why, len(why))
    assert not e
    assert "no" in why.value.decode().lower(), why.value.decode()
    opts = (ctypes.c_int64 * 7)(W, H, 0, FPS, 1, 0, 0)
    e = lib.kd_media_enc_open(b"video/x-vnd.on2.vp8", opts, why, len(why))
    assert not e
    assert "no" in why.value.decode().lower(), why.value.decode()


@pytest.mark.in_android
@pytest.mark.needs_gpu
@pytest.mark.parametrize("fmt,ext", [(0, "mp4"), (2, "3gp")], ids=["mp4", "3gp"])
def test_a_film_is_recorded_on_the_chip_and_read_back(lib, tmp_path, fmt, ext):
    path = tmp_path / f"film.{ext}"
    encode_film(lib, path, fmt, FRAMES)
    r = open_reader(lib, path)
    try:
        tracks, duration = reader_tracks(lib, r)
        assert len(tracks) == 1, tracks
        facts, got, extra = tracks[0]
        assert got == "video/avc", got
        assert facts[0] == 1 and facts[1] == W and facts[2] == H, facts
        assert abs(duration - FRAMES * 1000000 // FPS) < 200_000, duration
        assert lib.kd_media_in_pick(r, 0, 1) == 0
        samples = reader_samples(lib, r)
        assert len(samples) == FRAMES, len(samples)
        assert [s[1] for s in samples] == [n * 1000000 // FPS for n in range(FRAMES)]
        assert samples[0][3] == 1, "the first picture is not a key picture"
        packets = [(s[5], s[1], 0) for s in samples]
    finally:
        lib.kd_media_in_close(r)
    got = decode_pictures(lib, "video/avc", extra, W, H, packets)
    assert [code for _pts, code in got] == list(range(FRAMES)), got


@pytest.mark.in_android
@pytest.mark.needs_gpu
def test_a_ten_second_720p_recording_drops_no_picture(lib, tmp_path):
    path = tmp_path / "long.mp4"
    frames = 300
    encode_film(lib, path, 0, frames, 1280, 720, 30)
    r = open_reader(lib, path)
    try:
        tracks, duration = reader_tracks(lib, r)
        assert len(tracks) == 1, tracks
        assert lib.kd_media_in_pick(r, 0, 1) == 0
        samples = reader_samples(lib, r)
        assert len(samples) == frames, f"{len(samples)} of {frames} pictures"
        assert [s[1] for s in samples] == [n * 1000000 // 30 for n in range(frames)]
        assert abs(duration - 10_000_000) < 100_000, duration
    finally:
        lib.kd_media_in_close(r)


# --- inside Android: MediaCodec's encoders, MediaMuxer and MediaRecorder ---


def run_android(java_in_android, tmp_path, only=""):
    sources = [ROOT / "tests/runtime/java/EncodeTest.java", ROOT / "tests/runtime/java/SystemContext.java"]
    environment = java_in_android(sources, tmp_path / "java")
    # Inside Android the worktree is read-only; /data is the one folder both we and the app can write.
    name = tmp_path.name
    out = Path("/data/encode") / name
    out.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, "platform/logd.py", "--level", "E", "--", "platform/start.sh"]
    command += ["org.kitedroid.Runner", only, "org.kitedroid.media.EncodeTest"]
    done = subprocess.run(
        command,
        cwd=ROOT,
        env={**environment, "KD_ENCODE_OUT": str(out)},
        capture_output=True,
        text=True,
        errors="replace",
        timeout=180,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr[-6000:]
    return out


@pytest.mark.in_android
@pytest.mark.needs_desktop
def test_android_lists_encoders(lib, java_in_android, tmp_path):
    run_android(java_in_android, tmp_path, "testTheListHasEncoders")


@pytest.mark.in_android
@pytest.mark.needs_desktop
def test_android_records_a_tone_with_mediacodec_and_mediamuxer(lib, java_in_android, tmp_path):
    # With callbacks too, and it takes both tests.
    out = run_android(java_in_android, tmp_path, "testAToneIsRecorded")
    for name, mime, rate, channels in (
        ("tone-aac.m4a", "audio/mp4a-latm", 48000, 1),
        ("tone-async.m4a", "audio/mp4a-latm", 48000, 1),
        ("tone-opus.ogg", "audio/opus", 48000, 1),
        ("tone-opus.webm", "audio/opus", 48000, 1),
    ):
        path = out / name
        assert path.exists() and path.stat().st_size > 1000, name
        r = open_reader(lib, path)
        try:
            tracks, duration = reader_tracks(lib, r)
            assert len(tracks) == 1, (name, tracks)
            facts, got, extra = tracks[0]
            assert got == mime, (name, got)
            assert facts[1] == rate and facts[2] == channels, (name, facts)
            assert abs(duration - 1_000_000) < 250_000, (name, duration)
            assert lib.kd_media_in_pick(r, 0, 1) == 0
            packets = [(s[5], s[1], 0) for s in reader_samples(lib, r)]
        finally:
            lib.kd_media_in_close(r)
        got_rate, samples = decode_sound(lib, mime, extra, rate, channels, packets)
        left = samples[0::channels]
        middle = left[len(left) // 10 : -len(left) // 10]
        crossings = sum(1 for a, b in itertools.pairwise(middle) if (a < 0) != (b < 0))
        hz = crossings / 2 * got_rate / len(middle)
        assert abs(hz - 440) < 20, (name, hz)


@pytest.mark.in_android
@pytest.mark.needs_desktop
@pytest.mark.needs_gpu
def test_android_records_a_film_from_an_input_surface(lib, java_in_android, tmp_path):
    out = run_android(java_in_android, tmp_path, "testAFilmIsRecorded")
    path = out / "film.mp4"
    assert path.exists() and path.stat().st_size > 1000
    r = open_reader(lib, path)
    try:
        tracks, _duration = reader_tracks(lib, r)
        assert len(tracks) == 1, tracks
        facts, got, extra = tracks[0]
        assert got == "video/avc", got
        assert facts[1] == W and facts[2] == H, facts
        assert lib.kd_media_in_pick(r, 0, 1) == 0
        samples = reader_samples(lib, r)
        assert len(samples) == FRAMES, len(samples)
        packets = [(s[5], s[1], 0) for s in samples]
    finally:
        lib.kd_media_in_close(r)
    got = decode_pictures(lib, "video/avc", extra, W, H, packets)
    assert [code for _pts, code in got] == list(range(FRAMES)), got


@pytest.mark.in_android
@pytest.mark.needs_desktop
@pytest.mark.needs_gpu
def test_android_records_a_film_with_mediarecorder(lib, java_in_android, tmp_path):
    out = run_android(java_in_android, tmp_path, "testMediaRecorderRecordsAFilm")
    path = out / "recorder.mp4"
    assert path.exists() and path.stat().st_size > 1000
    r = open_reader(lib, path)
    try:
        tracks, _duration = reader_tracks(lib, r)
        assert len(tracks) == 1, tracks
        facts, got, extra = tracks[0]
        assert got == "video/avc", got
        assert facts[1] == W and facts[2] == H, facts
        assert lib.kd_media_in_pick(r, 0, 1) == 0
        samples = reader_samples(lib, r)
        assert len(samples) >= FRAMES - 2, len(samples)
        packets = [(s[5], s[1], 0) for s in samples]
    finally:
        lib.kd_media_in_close(r)
    got = decode_pictures(lib, "video/avc", extra, W, H, packets)
    assert len(got) == len(packets), (len(got), len(packets))


@pytest.mark.in_android
@pytest.mark.needs_desktop
def test_android_records_with_mediarecorder(lib, java_in_android, tmp_path):
    out = run_android(java_in_android, tmp_path, "testMediaRecorderRecordsSound")
    path = out / "recorder.m4a"
    assert path.exists() and path.stat().st_size > 1000
    r = open_reader(lib, path)
    try:
        tracks, duration = reader_tracks(lib, r)
        assert len(tracks) == 1, tracks
        facts, got, _extra = tracks[0]
        assert got == "audio/mp4a-latm", got
        assert facts[1] == RATE and facts[2] == 1, facts
        assert abs(duration - 1_000_000) < 400_000, duration
    finally:
        lib.kd_media_in_close(r)
