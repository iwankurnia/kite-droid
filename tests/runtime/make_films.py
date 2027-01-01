#!/usr/bin/env python3
"""Makes the made-up films the decoder tests use (M5.3). Run in the media image, which has ffmpeg.

Every picture carries its number as eight black or white bars across the top: bar i is white when bit i of
the frame's number is set. The sound is a 440 Hz tone. The films are elementary streams (Annex B for H.264
and HEVC, IVF for VP8, VP9 and AV1, ADTS for AAC, raw frames for MP3 and FLAC, Ogg for Vorbis and Opus),
because M5.3 decodes streams and M5.4 adds the containers.
"""

import math
import struct
import subprocess
import sys
import wave
from pathlib import Path

W, H, FRAMES, FPS = 160, 120, 12, 10
BARS = 8
BAR_W = 16
BAR_TOP, BAR_BOTTOM = 10, 90


def frame_rgb(n: int) -> bytes:
    row = bytearray()
    for x in range(W):
        if x < BARS * BAR_W:
            bit = (n >> (x // BAR_W)) & 1
            row += bytes([255, 255, 255]) if bit else bytes([0, 0, 0])
        else:
            row += bytes([128, 128, 128])
    body = bytes(row) * (BAR_BOTTOM - BAR_TOP)
    plain = bytes(row)
    return plain * BAR_TOP + body + plain * (H - BAR_BOTTOM)


def encode_video(out: Path, codec: list[str], frames: int, w: int, h: int, fps: int, fmt: str, extra=()):
    cmd = [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{w}x{h}",
        "-r",
        str(fps),
        "-i",
        "-",
        *codec,
        *extra,
        "-f",
        fmt,
        str(out),
    ]
    data = (
        b"".join(frame_rgb(n) for n in range(frames))
        if (w, h) == (W, H)
        else b"".join(frame_rgb(n % 256).ljust(w * h * 3, b"\x80") for n in range(frames))
    )
    subprocess.run(cmd, input=data, check=True)


def make_tone(path: Path, seconds: float = 1.0, rate: int = 44100):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = bytearray()
        for i in range(int(seconds * rate)):
            v = int(12000 * math.sin(2 * math.pi * 440 * i / rate))
            frames += struct.pack("<hh", v, v)
        w.writeframes(bytes(frames))


def main():
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "build/films")
    out.mkdir(parents=True, exist_ok=True)
    if (out / "h264.h264").exists() and (out / "opus.ogg").exists():
        print(f"films: already in {out}")
        return
    encode_video(
        out / "h264.h264",
        ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "4", "-bf", "0", "-crf", "12"],
        FRAMES,
        W,
        H,
        FPS,
        "h264",
    )
    encode_video(
        out / "hevc.hevc",
        [
            "-c:v",
            "libx265",
            "-pix_fmt",
            "yuv420p",
            "-x265-params",
            "log-level=error:keyint=4:bframes=0",
            "-crf",
            "12",
        ],
        FRAMES,
        W,
        H,
        FPS,
        "hevc",
    )
    encode_video(out / "vp8.ivf", ["-c:v", "libvpx", "-b:v", "2M", "-g", "4"], FRAMES, W, H, FPS, "ivf")
    encode_video(out / "vp9.ivf", ["-c:v", "libvpx-vp9", "-b:v", "2M", "-g", "4"], FRAMES, W, H, FPS, "ivf")
    encode_video(
        out / "av1.ivf",
        ["-c:v", "libaom-av1", "-cpu-used", "8", "-crf", "20", "-g", "4"],
        FRAMES,
        W,
        H,
        FPS,
        "ivf",
    )
    # 1080p60 H.264: the film the chip's decoder is timed on.
    encode_video(
        out / "h264_1080p60.h264",
        [
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-g",
            "30",
            "-bf",
            "0",
            "-crf",
            "20",
        ],
        60,
        1920,
        1080,
        60,
        "h264",
    )
    tone = out / "tone.wav"
    make_tone(tone)
    for name, codec, fmt in (
        ("aac.aac", ["-c:a", "aac", "-b:a", "128k"], "adts"),
        ("mp3.mp3", ["-c:a", "libmp3lame", "-b:a", "128k"], "mp3"),
        ("flac.flac", ["-c:a", "flac"], "flac"),
        ("vorbis.ogg", ["-c:a", "libvorbis", "-q:a", "5"], "ogg"),
        ("opus.ogg", ["-c:a", "libopus", "-b:a", "96k"], "ogg"),
    ):
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(tone), *codec, "-f", fmt, str(out / name)],
            check=True,
        )
    tone.unlink()
    print(f"films: made in {out}")


if __name__ == "__main__":
    main()
