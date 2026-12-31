"""The bridge to the desktop's C library, inside Android and with this computer's own libraries
(tests/runtime/native/bridge_test.c). docs/bridge.md says how it works."""

import os
import re
import subprocess
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = [pytest.mark.in_android, pytest.mark.needs_desktop]


@pytest.fixture(scope="module")
def program():
    # Under /data: Android's linker refuses a library in /tmp (T57).
    with tempfile.TemporaryDirectory(dir="/data") as folder:
        built = Path(folder, "test/bridge_test")
        make = ["make", "-s", "-C", ROOT / "runtime/native", f"BUILD={folder}"]
        subprocess.run([*make, f"{folder}/libkd_bridge.so", built], check=True)
        yield built


def ask(program: Path, *words: object, seconds: int = 60) -> str:
    """Starts the program with Android's own linker. It ends well only if every check in it held."""
    done = subprocess.run(
        ["/apex/com.android.runtime/bin/linker64", program, *map(str, words)],
        env={**os.environ, "LD_LIBRARY_PATH": str(program.parents[1])},
        capture_output=True,
        text=True,
        timeout=seconds,
        check=False,
    )
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    return done.stdout


def numbers(said: str) -> list[float]:
    return [float(number) for number in re.findall(r"[\d.]+", said)]


def test_many_threads_call_while_signals_arrive(program):
    """The plan's numbers, three runs in a row. A million calls each take a fraction of a second, so the
    signals come as fast as they can here, and at a hundred a second below."""
    for _ in range(3):
        said = ask(program, "calls", 64, 1_000_000, 20_000)
        assert " 0 wrong" in said, said


def test_a_hundred_signals_a_second_for_seconds(program):
    said = ask(program, "calls", 64, 20_000_000, 100)
    assert " 0 wrong" in said, said
    assert numbers(said)[3] >= 20, f"too few signals arrived for this to say anything: {said}"


def test_a_call_costs_less_than_100_ns(program):
    assert numbers(ask(program, "cost"))[0] < 100


def test_threads_that_end_give_their_partner_back(program):
    assert "same partner" in ask(program, "threads", 1000)


def test_control_words_are_kept(program):
    assert "kept" in ask(program, "control")


def test_who_asks_for_a_handler_gets_the_real_one(program):
    assert "real" in ask(program, "handlers")


def test_what_is_missing_is_named(program):
    library, function = ask(program, "missing").splitlines()
    assert "libkd-nothing.so.1" in library
    assert "kd_nothing" in function


def opened_elsewhere(said: str) -> set[str]:
    """The libraries in memory that come neither from Android nor from what the box is given."""
    paths = {line.split(maxsplit=5)[5] for line in said.splitlines() if len(line.split(maxsplit=5)) == 6}
    ours = ("/host/", "/apex/", "/system/", "/data/")
    return {path for path in paths if ".so" in path and not path.startswith(ours)}


def test_the_desktops_driver_starts(program):
    said = ask(program, "renderer")
    assert re.match(r"EGL 1\.\d, \S", said), said[:300]
    # In this container there are other libraries, of its own system: none may have been taken by mistake.
    assert opened_elsewhere(said) == set()


@pytest.mark.needs_gpu
def test_it_draws_with_the_chip(program):
    driver = ask(program, "renderer").partition("\n")[0]
    assert driver.startswith("EGL ")
    assert not re.search("llvmpipe|softpipe|swrast", driver), driver
