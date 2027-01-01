"""Android's native media interfaces (M5.5): AMediaFormat, AMediaExtractor, AMediaCodec and AImageReader
inside Android (tests/runtime/native/ndk_media_test.c). docs/media.md says how it works."""

import os
import re
import subprocess
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FILM = ROOT / "build/films/film.mp4"
pytestmark = [pytest.mark.in_android, pytest.mark.needs_desktop]


@pytest.fixture(scope="module")
def program():
    if not FILM.exists():
        pytest.skip("the films are not made")
    # Under /data: Android's linker refuses a library in /tmp (T57).
    with tempfile.TemporaryDirectory(dir="/data") as folder:
        built = Path(folder, "test/ndk_media_test")
        make = ["make", "-s", "-C", ROOT / "runtime/native", f"BUILD={folder}"]
        subprocess.run(
            [
                *make,
                f"{folder}/libkd_binder.so",
                f"{folder}/libkd_bridge.so",
                f"{folder}/libkd_graphics.so",
                f"{folder}/libkd_ndk_media.so",
                built,
            ],
            check=True,
        )
        yield built


def ask(program: Path, *words: object) -> str:
    """Starts the program with Android's own linker. It ends well only if every check in it held."""
    folder = program.parents[1]
    preload = ":".join(f"{folder}/libkd_{name}.so" for name in ("binder", "bridge", "graphics", "ndk_media"))
    done = subprocess.run(
        ["/apex/com.android.runtime/bin/linker64", program, *map(str, words)],
        env={**os.environ, "LD_LIBRARY_PATH": str(folder), "LD_PRELOAD": preload, "KD_NATIVE": str(folder)},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, f"{done.returncode}\n{done.stdout[-2000:]}{done.stderr[-2000:]}"
    return done.stdout


def test_the_native_decoder_makes_the_films_pictures_in_memory(program):
    said = ask(program, "memory", FILM)
    assert "memory 12" in said, said
    names = re.findall(r"^name (\S+)$", said, re.MULTILINE)
    assert names in (["c2.kite.chip.avc.decoder"], ["c2.android.avc.decoder"]), names


def test_the_native_decoder_shows_the_film_in_a_window(program):
    assert "surface 12" in ask(program, "surface", FILM)


def test_callbacks_come_on_our_own_thread(program):
    assert "async 12" in ask(program, "async", FILM)


def test_the_native_decoder_plays_the_sound(program):
    match = re.search(r"^audio (\d+) (\d+) (\d+) (\d+)$", ask(program, "audio", FILM), re.MULTILINE)
    assert match, "no audio line"
    size, rate, channels, rms = map(int, match.groups())
    assert size > 0 and rate == 44100 and channels == 2 and rms > 1000, match.groups()


def test_formats_and_bad_handles(program):
    assert "format ok" in ask(program, "format")


@pytest.mark.needs_gpu
def test_the_chip_is_used_when_there_is_one(program):
    assert "name c2.kite.chip.avc.decoder" in ask(program, "memory", FILM)
