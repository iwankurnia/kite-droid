#!/usr/bin/env python3
"""Makes the made-up films the decoder tests use (M5.3) and the containers the reader tests use (M5.4). Run in
the media image, which has ffmpeg.

Every picture carries its number as eight black or white bars across the top: bar i is white when bit i of
the frame's number is set. The sound is a 440 Hz tone. The films are elementary streams (Annex B for H.264
and HEVC, IVF for VP8, VP9 and AV1, ADTS for AAC, raw frames for MP3 and FLAC, Ogg for Vorbis and Opus),
because M5.3 decodes streams; M5.4 adds the containers (film.mp4, film.mkv, film.webm, film.ts and a local
HLS playlist), songs with tags and a cover, and flash.mp4: a white flash and a 1 kHz beep in the same
moment, twice, for measuring how far apart picture and sound are.
"""

import math
import struct
import subprocess
import sys
import tempfile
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


FLASH_W, FLASH_H, FLASH_FPS, FLASH_SECONDS = 160, 120, 25, 6
FLASH_AT = (1.0, 3.0)
FLASH_FRAMES = 2
BEEP_HZ = 1000


def flash_frames():
    """The flash film's pictures: dark, white for two frames at each flash time."""
    dark = bytes([20, 20, 20]) * (FLASH_W * FLASH_H)
    white = bytes([255, 255, 255]) * (FLASH_W * FLASH_H)
    flashes = {round(at * FLASH_FPS) + n for at in FLASH_AT for n in range(FLASH_FRAMES)}
    return b"".join(white if n in flashes else dark for n in range(FLASH_FPS * FLASH_SECONDS))


def flash_sound():
    """The flash film's sound: silence, and a 1 kHz tone for as long as each flash."""
    rate = 48000
    frames = bytearray()
    for i in range(rate * FLASH_SECONDS):
        t = i / rate
        loud = any(at <= t < at + FLASH_FRAMES / FLASH_FPS for at in FLASH_AT)
        v = int(12000 * math.sin(2 * math.pi * BEEP_HZ * t)) if loud else 0
        frames += struct.pack("<hh", v, v)
    return bytes(frames)


def make_flash(out: Path):
    # Two inputs cannot both come from stdin: each reads its own file.
    with tempfile.TemporaryDirectory() as folder:
        video = Path(folder) / "flash.rgb"
        sound = Path(folder) / "flash.pcm"
        video.write_bytes(flash_frames())
        sound.write_bytes(flash_sound())
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb24",
                "-s",
                f"{FLASH_W}x{FLASH_H}",
                "-r",
                str(FLASH_FPS),
                "-i",
                str(video),
                "-f",
                "s16le",
                "-ar",
                "48000",
                "-ac",
                "2",
                "-i",
                str(sound),
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-g",
                str(FLASH_FPS),
                "-bf",
                "0",
                "-crf",
                "12",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-shortest",
                str(out / "flash.mp4"),
            ],
            check=True,
        )
    (out / "flash.ok").write_text("made\n")


def make_long_song(out: Path):
    """A minute of one tone with a title and a plain magenta cover: what a real player plays in a test."""
    tone, cover = out / "long.wav", out / "long.png"
    make_tone(tone, 60.0)
    picture = ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=magenta:s=256x256"]
    subprocess.run([*picture, "-frames:v", "1", str(cover)], check=True)
    song = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(tone), "-i", str(cover), "-map", "0:a"]
    song += ["-map", "1:v", "-c:v", "copy", "-disposition:v", "attached_pic", "-c:a", "libmp3lame"]
    song += ["-b:a", "64k", "-id3v2_version", "3", "-metadata", "title=Long Kite Song"]
    song += ["-metadata", "artist=Kite Test", "-metadata", "album=Long Made Up", str(out / "long.mp3")]
    subprocess.run(song, check=True)
    tone.unlink()
    cover.unlink()


def make_containers(out: Path):
    """The same film in the containers Android reads, a local HLS playlist, and songs with tags and covers."""
    cover = out / "cover.png"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=red:s=64x64",
            "-frames:v",
            "1",
            str(cover),
        ],
        check=True,
    )
    film = ["-i", str(out / "h264.h264"), "-i", str(out / "aac.aac")]
    for name, extra in (
        ("film.mp4", []),
        ("film.mkv", []),
        ("film.ts", ["-f", "mpegts"]),
    ):
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", *film, "-c", "copy", *extra, str(out / name)], check=True
        )
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(out / "vp8.ivf"),
            "-i",
            str(out / "opus.ogg"),
            "-c",
            "copy",
            str(out / "film.webm"),
        ],
        check=True,
    )
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(out / "h264.h264"),
            "-c",
            "copy",
            str(out / "silent.mp4"),
        ],
        check=True,
    )
    copied = [
        # Large, with its index at the end, as most films are.
        ("h264_far.mp4", "noise.h264", []),
        # With as much in its comments as a cover picture takes.
        ("vorbis_art.ogg", "vorbis.ogg", ["-metadata", "comment=" + "x" * 100000]),
    ]
    noise = ["-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=4,noise=alls=40:allf=t"]
    noise += ["-c:v", "libx264", "-preset", "veryfast", "-b:v", "4M", "-bf", "0", "-g", "30"]
    noise += [str(out / "noise.h264")]
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *noise], check=True)
    for name, made_from, extra in copied:
        source = ["-i", str(out / made_from), "-c", "copy", *extra]
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *source, str(out / name)], check=True)
    (out / "noise.h264").unlink()
    hls = out / "hls"
    hls.mkdir(exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(out / "film.ts"),
            "-c",
            "copy",
            "-f",
            "hls",
            "-hls_time",
            "0.4",
            "-hls_list_size",
            "0",
            "-hls_segment_filename",
            str(hls / "seg%d.ts"),
            str(hls / "index.m3u8"),
        ],
        check=True,
    )
    tags = ["-metadata", "title=Kite Tone", "-metadata", "artist=Kite Test", "-metadata", "album=Made Up"]
    song = [
        "-i",
        str(out / "sound.wav"),
        "-i",
        str(cover),
        "-map",
        "0:a",
        "-map",
        "1:v",
        "-c:v",
        "copy",
        "-disposition:v",
        "attached_pic",
        *tags,
    ]
    for name, codec in (
        ("music.mp3", ["-c:a", "libmp3lame", "-b:a", "128k", "-id3v2_version", "3"]),
        ("music.flac", ["-c:a", "flac"]),
        ("music.m4a", ["-c:a", "aac", "-b:a", "128k"]),
    ):
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *song, *codec, str(out / name)], check=True)
    cover.unlink()
    make_long_song(out)
    # Goes up when a film is added, so that they are made anew.
    (out / "films.4").write_text("made\n")


def main():
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "build/films")
    out.mkdir(parents=True, exist_ok=True)
    if (
        (out / "h264.h264").exists()
        and (out / "opus.ogg").exists()
        and (out / "flash.ok").exists()
        and (out / "silent.mp4").exists()
        and (out / "films.4").exists()
    ):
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
    # Neither an even width nor an even height.
    encode_video(out / "odd.ivf", ["-c:v", "libvpx", "-vf", "scale=161:91"], 2, W, H, FPS, "ivf")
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
    tone = out / "sound.wav"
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
    make_containers(out)
    make_flash(out)
    print(f"films: made in {out}")


if __name__ == "__main__":
    main()
