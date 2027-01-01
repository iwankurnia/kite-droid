"""The decoders (M5.3): made-up films decoded on the processor, and on the chip where there is one.

The films are made by tests/runtime/make_films.py in the media image (tools/kd build). Every picture carries
its number as eight black or white bars across the top; the sound is a 440 Hz tone.
"""

import ctypes
import itertools
import math
import struct
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LIBRARY = ROOT / "build/bridge/libkd_media.so"
FILMS = ROOT / "build/films"
W, H, FRAMES, FPS = 160, 120, 12, 10
BARS, BAR_W, BAR_Y = 8, 16, 50


def load():
    lib = ctypes.CDLL(str(LIBRARY))
    lib.kd_media_chip.argtypes = [ctypes.c_char_p]
    lib.kd_media_chip.restype = ctypes.c_int
    lib.kd_media_profiles.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_int), ctypes.c_int]
    lib.kd_media_profiles.restype = ctypes.c_int
    lib.kd_media_limits.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_int64)]
    lib.kd_media_limits.restype = ctypes.c_int
    lib.kd_media_codecs.argtypes = [ctypes.c_char_p, ctypes.c_int]
    lib.kd_media_codecs.restype = ctypes.c_int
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
    lib.kd_media_flush.argtypes = [ctypes.c_void_p]
    lib.kd_media_flush.restype = ctypes.c_int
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
    if not FILMS.exists():
        pytest.skip("the films are not made")
    return load()


def open_dec(lib, mime, extra=b"", w=0, h=0, rate=0, channels=0, chip=0, fmt=2):
    keep = ctypes.create_string_buffer(extra, len(extra)) if extra else None
    opts = (ctypes.c_int64 * 6)(ctypes.addressof(keep) if keep else 0, len(extra), w, h, chip, fmt)
    why = ctypes.create_string_buffer(256)
    dec = lib.kd_media_open(mime.encode(), opts, why, len(why))
    assert dec, why.value.decode()
    return dec, keep


def send(lib, dec, data, pts, end=0):
    buf = ctypes.create_string_buffer(data, len(data)) if data else None
    r = lib.kd_media_send(dec, buf, len(data), pts, end)
    assert r == 0, f"send returned {r}"
    return buf


def frames_of(lib, dec, packets, info_size=10):
    """Sends every packet and collects the frames as (info, frame)."""
    out = []
    info = (ctypes.c_int64 * info_size)()
    for data, pts, end in [*packets, (b"", 0, 1)]:
        keep = send(lib, dec, data, pts, end)
        while True:
            f = lib.kd_media_get(dec, info)
            if not f:
                if info[0] in (1, 2):
                    break
                raise AssertionError(f"decoder broke: {info[0]}")
            out.append((list(info), f))
            if len(out) > 10000:
                raise AssertionError("too many frames")
        del keep
    return out


# --- the films' shapes ---


def annexb(data):
    nals = []
    i = data.find(b"\x00\x00\x01")
    while i >= 0:
        start = i + 3
        j = data.find(b"\x00\x00\x01", start)
        end = j if j >= 0 else len(data)
        nals.append(data[start:end].rstrip(b"\x00"))
        i = j
    return nals


def h264_packets(data):
    packets, params, pts = [], b"", 0
    for nal in annexb(data):
        t = nal[0] & 0x1F
        if t in (6, 7, 8, 9):
            params += b"\x00\x00\x00\x01" + nal
            continue
        packets.append((params + b"\x00\x00\x00\x01" + nal, pts * 1000000 // FPS, 0))
        pts += 1
    return packets


def hevc_packets(data):
    packets, params, pts = [], b"", 0
    for nal in annexb(data):
        t = (nal[0] >> 1) & 0x3F
        if t in (32, 33, 34, 39):
            params += b"\x00\x00\x00\x01" + nal
            continue
        packets.append((params + b"\x00\x00\x00\x01" + nal, pts * 1000000 // FPS, 0))
        pts += 1
    return packets


def ivf_packets(data):
    assert data[:4] == b"DKIF"
    i, pts, packets = 32, 0, []
    while i + 12 <= len(data):
        size, _ = struct.unpack_from("<IQ", data, i)
        i += 12
        packets.append((data[i : i + size], pts * 1000000 // FPS, 0))
        i += size
        pts += 1
    return packets


def adts_packets(data):
    i, pts, packets = 0, 0, []
    while i + 7 <= len(data):
        assert data[i] == 0xFF and (data[i + 1] & 0xF0) == 0xF0
        n = ((data[i + 3] & 3) << 11) | (data[i + 4] << 3) | (data[i + 5] >> 5)
        packets.append((data[i : i + n], pts, 0))
        i += n
        pts += 1024 * 1000000 // 44100
    return packets


MP3_BITRATES = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320]
MP3_RATES = [44100, 48000, 32000]


def mp3_packets(data):
    i, pts, packets = 0, 0, []
    while i + 4 <= len(data):
        if data[i] != 0xFF or (data[i + 1] & 0xE0) != 0xE0:
            i += 1
            continue
        br = MP3_BITRATES[(data[i + 2] >> 4) & 0xF]
        sr = MP3_RATES[(data[i + 2] >> 2) & 3]
        pad = (data[i + 2] >> 1) & 1
        n = 144 * br * 1000 // sr + pad
        packets.append((data[i : i + n], pts, 0))
        i += n
        pts += 1152 * 1000000 // sr
    return packets


def flac_crc8(b):
    c = 0
    for x in b:
        c ^= x
        for _ in range(8):
            c = ((c << 1) ^ 0x07) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


def flac_frames(data):
    assert data[:4] == b"fLaC"
    i = 4
    info = b""
    while True:
        last = data[i] & 0x80
        kind = data[i] & 0x7F
        n = int.from_bytes(data[i + 1 : i + 4], "big")
        if kind == 0:
            info = data[i + 4 : i + 4 + n]
        i += 4 + n
        if last:
            break
    starts = []
    j = i
    while j + 6 < len(data):
        if data[j] == 0xFF and (data[j + 1] & 0xFE) == 0xF8:
            b = data[j + 4]
            if b < 0x80:
                n = 1
            elif (b & 0xE0) == 0xC0:
                n = 2
            elif (b & 0xF0) == 0xE0:
                n = 3
            elif (b & 0xF8) == 0xF0:
                n = 4
            elif (b & 0xFC) == 0xF8:
                n = 5
            elif (b & 0xFE) == 0xFC:
                n = 6
            else:
                n = 7
            k = j + 4 + n
            bs = (data[j + 2] >> 4) & 0xF
            sr = data[j + 2] & 0xF
            if bs == 6:
                k += 1
            elif bs == 7:
                k += 2
            if sr == 12:
                k += 1
            elif sr in (13, 14):
                k += 2
            if k < len(data) and flac_crc8(data[j:k]) == data[k]:
                starts.append(j)
                j = k + 1
                continue
        j += 1
    packets = []
    for n, s in enumerate(starts):
        e = starts[n + 1] if n + 1 < len(starts) else len(data)
        packets.append((data[s:e], n * 4096 * 1000000 // 44100, 0))
    return info, packets


def ogg_packets(data):
    packets, cur, i = [], b"", 0
    while i + 27 <= len(data):
        assert data[i : i + 4] == b"OggS"
        nseg = data[i + 26]
        segs = data[i + 27 : i + 27 + nseg]
        body = i + 27 + nseg
        for s in segs:
            cur += data[body : body + s]
            body += s
            if s < 255:
                packets.append(cur)
                cur = b""
        i = body
    return packets


def xiph_len(n):
    out = bytearray()
    while n >= 255:
        out.append(255)
        n -= 255
    out.append(n)
    return bytes(out)


def vorbis_film(data):
    p = ogg_packets(data)
    extra = bytes([2]) + xiph_len(len(p[0])) + xiph_len(len(p[1])) + p[0] + p[1] + p[2]
    return extra, [(pkt, n * 1024 * 1000000 // 44100, 0) for n, pkt in enumerate(p[3:])]


def opus_film(data):
    p = ogg_packets(data)
    return p[0], [(pkt, n * 960 * 1000000 // 48000, 0) for n, pkt in enumerate(p[2:])]


def code_of(rgba, w, h):
    code = 0
    for i in range(BARS):
        x = i * BAR_W + BAR_W // 2
        r, g, b = rgba[(BAR_Y * w + x) * 4 : (BAR_Y * w + x) * 4 + 3]
        if (r + g + b) // 3 > 128:
            code |= 1 << i
    return code


# --- the tests ---


def test_the_list_says_what_we_decode(lib):
    out = ctypes.create_string_buffer(1024)
    n = lib.kd_media_codecs(out, len(out))
    mimes = out.value.decode().split()
    assert n == len(out.value)
    for m in (
        "video/avc",
        "video/hevc",
        "video/x-vnd.on2.vp8",
        "video/x-vnd.on2.vp9",
        "video/av01",
        "audio/mp4a-latm",
        "audio/mpeg",
        "audio/flac",
        "audio/vorbis",
        "audio/opus",
    ):
        assert m in mimes, m


VIDEO = [
    ("video/avc", "h264.h264", h264_packets),
    ("video/hevc", "hevc.hevc", hevc_packets),
    ("video/x-vnd.on2.vp8", "vp8.ivf", ivf_packets),
    ("video/x-vnd.on2.vp9", "vp9.ivf", ivf_packets),
    ("video/av01", "av1.ivf", ivf_packets),
]


@pytest.mark.parametrize("mime,name,parse", VIDEO, ids=[v[1] for v in VIDEO])
def test_a_video_film_decodes_to_the_right_pictures(lib, mime, name, parse):
    packets = parse((FILMS / name).read_bytes())
    dec, _keep = open_dec(lib, mime)
    lib.kd_media_start(dec)
    got = frames_of(lib, dec, packets)
    assert len(got) == FRAMES
    out = ctypes.create_string_buffer(W * H * 4)
    for n, (info, frame) in enumerate(got):
        assert info[0] == 0 and info[2] == W and info[3] == H, info
        assert info[1] == n * 1000000 // FPS, (n, info[1])
        assert lib.kd_media_copy(dec, frame, out, W, H, 1) == 0
        assert code_of(out.raw, W, H) == n, f"picture {n} has the wrong number"
        assert info[9] == (1 if n % 4 == 0 else 0), f"picture {n} key flag"
        lib.kd_media_free_frame(dec, frame)
    lib.kd_media_close(dec)


def test_a_picture_of_an_odd_size_stays_in_its_room(lib):
    dec, _ = open_dec(lib, "video/x-vnd.on2.vp8", w=161, h=91)
    (facts, frame), *rest = frames_of(lib, dec, ivf_packets((FILMS / "odd.ivf").read_bytes()))
    assert facts[2:4] == [161, 91]
    for kind in (0, 2):
        size = 162 * 92 * 3 // 2
        out = ctypes.create_string_buffer(b"\xa5" * (size + 256), size + 256)
        assert lib.kd_media_copy(dec, frame, out, 161, 91, kind) == 0
        assert out.raw[size:] == b"\xa5" * 256
        # The grey of the picture's right side: no colour, so 128 in each.
        assert all(abs(one - 128) < 12 for one in out.raw[162 * 92 : 162 * 92 + 161]), kind
    for _, one in [(facts, frame), *rest]:
        lib.kd_media_free_frame(dec, one)
    lib.kd_media_close(dec)


def test_flush_then_a_keyframe_lands_on_the_right_picture(lib):
    packets = h264_packets((FILMS / "h264.h264").read_bytes())
    dec, _keep = open_dec(lib, "video/avc")
    lib.kd_media_start(dec)
    got = frames_of(lib, dec, packets[:6])
    out = ctypes.create_string_buffer(W * H * 4)
    codes = []
    for info, frame in got:
        lib.kd_media_copy(dec, frame, out, W, H, 1)
        codes.append(code_of(out.raw, W, H))
        lib.kd_media_free_frame(dec, frame)
    assert codes == [0, 1, 2, 3, 4, 5]
    assert lib.kd_media_flush(dec) == 0
    got = frames_of(lib, dec, packets[4:8])
    codes = []
    for info, frame in got:
        lib.kd_media_copy(dec, frame, out, W, H, 1)
        codes.append(code_of(out.raw, W, H))
        lib.kd_media_free_frame(dec, frame)
    assert codes == [4, 5, 6, 7]
    lib.kd_media_close(dec)


AUDIO = [
    ("audio/mp4a-latm", "aac.aac", lambda d: (b"", adts_packets(d))),
    ("audio/mpeg", "mp3.mp3", lambda d: (b"", mp3_packets(d))),
    ("audio/flac", "flac.flac", flac_frames),
    ("audio/vorbis", "vorbis.ogg", vorbis_film),
    ("audio/opus", "opus.ogg", opus_film),
]


@pytest.mark.parametrize("mime,name,parse", AUDIO, ids=[a[1] for a in AUDIO])
def test_an_audio_film_decodes_to_its_tone(lib, mime, name, parse):
    extra, packets = parse((FILMS / name).read_bytes())
    dec, _keep = open_dec(lib, mime, extra, rate=44100, channels=2)
    lib.kd_media_start(dec)
    got = frames_of(lib, dec, packets)
    assert got, "no sound came out"
    room = 1 << 16
    out = ctypes.create_string_buffer(room)
    samples = []
    rate = 0
    for info, frame in got:
        n = lib.kd_media_sound(dec, frame, out, room)
        assert n > 0
        rate = info[2]
        samples.extend(struct.unpack(f"<{n // 2}h", out.raw[:n]))
        lib.kd_media_free_frame(dec, frame)
    assert rate in (44100, 48000), rate
    assert abs(len(samples) // 2 - rate) < rate // 10, len(samples) // 2
    left = samples[0::2]
    rms = math.sqrt(sum(v * v for v in left) / len(left))
    assert rms > 3000, rms
    # The first and last tenth are the encoder's padding, not the tone.
    middle = left[len(left) // 10 : -len(left) // 10]
    crossings = sum(1 for a, b in itertools.pairwise(middle) if (a < 0) != (b < 0))
    hz = crossings / 2 * rate / len(middle)
    assert abs(hz - 440) < 20, hz
    lib.kd_media_close(dec)


@pytest.mark.in_android
@pytest.mark.needs_gpu
def test_the_chip_says_what_it_can_decode(lib):
    assert lib.kd_media_chip(b"video/avc") == 1
    out = (ctypes.c_int * 32)()
    n = lib.kd_media_profiles(b"video/avc", out, 32)
    assert n > 0
    limits = (ctypes.c_int64 * 3)()
    assert lib.kd_media_limits(b"video/avc", limits) == 1
    assert limits[0] >= 1920 and limits[1] >= 1080, list(limits)


@pytest.mark.in_android
@pytest.mark.needs_gpu
def test_1080p60_h264_on_the_chip_is_not_late_and_cheap(lib):
    packets = h264_packets((FILMS / "h264_1080p60.h264").read_bytes())
    assert len(packets) == 60
    dec, _keep = open_dec(lib, "video/avc", chip=1)
    lib.kd_media_start(dec)
    info = (ctypes.c_int64 * 10)()
    cpu0, wall0 = time.process_time(), time.monotonic()
    count, on_chip = 0, 0
    for data, pts, end in [*packets, (b"", 0, 1)]:
        send(lib, dec, data, pts, end)
        while True:
            f = lib.kd_media_get(dec, info)
            if not f:
                break
            count += 1
            on_chip += info[8]
            lib.kd_media_free_frame(dec, f)
    cpu, wall = time.process_time() - cpu0, time.monotonic() - wall0
    lib.kd_media_close(dec)
    assert count == 60, count
    assert on_chip == 60, f"{on_chip} of {count} frames were on the chip"
    assert wall < 1.0, f"{wall:.2f} s for a second of film: pictures would be late"
    assert cpu < 0.2, f"{cpu:.2f} s of one core for a second of film"


def test_damaged_data_does_not_end_the_app(lib):
    """Broken streams are normal: the decoder says no, and the next film still decodes."""
    import random

    rng = random.Random(7)
    for mime, name, parse in VIDEO:
        packets = parse((FILMS / name).read_bytes())
        dec, _keep = open_dec(lib, mime)
        lib.kd_media_start(dec)
        info = (ctypes.c_int64 * 10)()
        for data, pts, _end in packets[:6]:
            hurt = bytearray(data)
            for _ in range(max(1, len(hurt) // 8)):
                hurt[rng.randrange(len(hurt))] ^= rng.randrange(1, 256)
            buf = ctypes.create_string_buffer(bytes(hurt), len(hurt))
            lib.kd_media_send(dec, buf, len(hurt), pts, 0)
            while True:
                f = lib.kd_media_get(dec, info)
                if not f:
                    break
                lib.kd_media_free_frame(dec, f)
        lib.kd_media_close(dec)
    # Pure noise, too.
    for mime in (
        "video/avc",
        "video/hevc",
        "video/x-vnd.on2.vp9",
        "video/av01",
        "audio/mp4a-latm",
        "audio/opus",
    ):
        dec, _keep = open_dec(lib, mime)
        lib.kd_media_start(dec)
        info = (ctypes.c_int64 * 10)()
        for _ in range(20):
            noise = bytes(rng.randrange(256) for _ in range(rng.randrange(1, 400)))
            buf = ctypes.create_string_buffer(noise, len(noise))
            lib.kd_media_send(dec, buf, len(noise), 0, 0)
            while True:
                f = lib.kd_media_get(dec, info)
                if not f:
                    break
                lib.kd_media_free_frame(dec, f)
        lib.kd_media_close(dec)
    # A clean film still decodes right after all that.
    packets = h264_packets((FILMS / "h264.h264").read_bytes())
    dec, _keep = open_dec(lib, "video/avc")
    lib.kd_media_start(dec)
    got = frames_of(lib, dec, packets)
    assert len(got) == FRAMES
    out = ctypes.create_string_buffer(W * H * 4)
    lib.kd_media_copy(dec, got[-1][1], out, W, H, 1)
    assert code_of(out.raw, W, H) == FRAMES - 1
    lib.kd_media_free_frame(dec, got[-1][1])
    for _info, frame in got[:-1]:
        lib.kd_media_free_frame(dec, frame)
    lib.kd_media_close(dec)
