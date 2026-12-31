"""Android's libEGL with our driver, buffers and windows, on this computer's graphics chip
(tests/runtime/native/egl_test.c). docs/graphics.md says how it works."""

import os
import subprocess
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = [pytest.mark.in_android, pytest.mark.needs_desktop, pytest.mark.needs_gpu]


@pytest.fixture(scope="module")
def program():
    # Under /data: Android's linker refuses a library in /tmp (T57).
    with tempfile.TemporaryDirectory(dir="/data") as folder:
        built = Path(folder, "test/egl_test")
        make = ["make", "-s", "-C", ROOT / "runtime/native", f"BUILD={folder}"]
        subprocess.run([*make, f"{folder}/libkd_binder.so", built], check=True)
        yield built


def ask(program: Path, *words: object) -> str:
    """Starts the program with Android's own linker. It ends well only if every check in it held."""
    folder = program.parents[1]
    preload = ":".join(f"{folder}/libkd_{name}.so" for name in ("binder", "bridge", "graphics"))
    done = subprocess.run(
        ["/apex/com.android.runtime/bin/linker64", program, *map(str, words)],
        env={**os.environ, "LD_LIBRARY_PATH": str(folder), "LD_PRELOAD": preload, "KD_NATIVE": str(folder)},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, f"{done.returncode}\n{done.stdout[-2000:]}{done.stderr[-2000:]}"
    return done.stdout


def test_two_windows_and_a_dialog_show_every_picture(program):
    said = ask(program, "windows", 1000)
    assert "1000 pictures in each of 3 windows" in said
    assert "llvmpipe" not in said


def test_pictures_follow_the_size_and_old_buffers_go(program):
    assert "200 sizes" in ask(program, "resize", 200)


def test_surfaces_off_the_screen_keep_their_drawing(program):
    assert "kept" in ask(program, "off-screen")


def test_framebuffer_0_looks_like_framebuffer_0(program):
    assert ask(program, "framebuffer-0") == "0\n"


def test_chip_and_processor_share_a_buffer(program):
    assert "shared" in ask(program, "shared-buffer")


def test_an_image_keeps_its_buffer(program):
    assert "kept" in ask(program, "image")


def test_a_canvas_gets_plain_memory(program):
    assert "100 by" in ask(program, "by-processor", 100)


def test_a_closed_window_frees_who_waits(program):
    assert "ended" in ask(program, "close")


def test_a_window_closes_while_pictures_arrive(program):
    assert "2000 closed" in ask(program, "close-early", 2000)


def test_the_display_says_what_it_can(program):
    colours, names = ask(program, "extensions").splitlines()
    assert colours == "1"  # RGBA, eight bits each
    offered = set(names.split())
    assert {"EGL_KHR_swap_buffers_with_damage", "EGL_EXT_buffer_age"} <= offered
    assert not {name for name in offered if name.startswith("EGL_MESA")}, "an app could reach a buffer's file"
