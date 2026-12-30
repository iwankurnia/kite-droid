"""The runtime starts, inside the container that has Android in it (`tools/kd test`)."""

import importlib.util
import selectors
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.in_android

MAIN = "org.kitedroid.Main"
LINE = "kite-droid on Android 17 as kite-droid: ActivityThread and ServiceManager are there"
# Own memory of the idle process (M1.2). Do not raise it: say what takes it.
OWN_LIMIT_MB = 25


def load(name: str, path: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@dataclass
class Started:
    code: int
    printed: str
    complaints: str
    log: list[str]


def start(android_environment: dict[str, str], folder: Path, *words: str, **settings: str) -> Started:
    """One run of start.sh with the log listened to."""
    every = folder / "all.log"
    command = [sys.executable, "platform/logd.py", "--level", "F", "--file", str(every), "--"]
    done = subprocess.run(
        [*command, "platform/start.sh", *words],
        cwd=ROOT,
        env={**android_environment, **settings},
        capture_output=True,
        text=True,
        errors="replace",
        timeout=120,
        check=False,
    )
    return Started(done.returncode, done.stdout, done.stderr, every.read_text().splitlines())


@pytest.fixture(scope="module")
def run(android_environment, tmp_path_factory) -> Started:
    return start(android_environment, tmp_path_factory.mktemp("run"), MAIN)


def test_the_line_appears(run):
    # "as kite-droid" is Build.MODEL, which Android read from our property file.
    assert (run.code, run.printed) == (0, f"{LINE}\n"), run.complaints + "\n".join(run.log[-40:])


def test_our_boot_image_is_used(run):
    assert "I kite-droid: boot image in use: /data/boot/boot.art" in run.log
    complaints = [line for line in run.log if line[0] in "WEF" and ("boot image" in line or ".art" in line)]
    assert complaints == []


def test_no_boot_image_is_noticed(android_environment, tmp_path):
    done = start(android_environment, tmp_path, MAIN, KD_BOOT=str(tmp_path / "nothing"))
    assert done.code == 3, done.complaints
    assert "not in use" in done.complaints
    assert done.printed == ""


@pytest.mark.parametrize("broken", ["boot.art", "boot-framework.oat"])
def test_a_wrong_boot_image_is_noticed(android_environment, tmp_path, broken):
    boot = tmp_path / "boot"
    shutil.copytree("/data/boot", boot)
    part = boot / "x86_64" / broken
    part.chmod(0o644)
    part.write_bytes(b"not an image" + bytes(4096))
    done = start(android_environment, tmp_path, MAIN, KD_BOOT=str(boot))
    assert done.code == 3, done.complaints
    assert "not in use" in done.complaints


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("ro.product.model", "kite-droid"),
        ("ro.product.system.brand", "kite-droid"),
        # Longer than the room of a short value: bionic has to follow the offset.
        ("ro.build.version.known_codenames", None),
    ],
)
def test_androids_own_reader_finds_the_properties(name, expected):
    props = load("kd_props", "platform/props.py")
    expected = expected or props.properties(ROOT / "cache/android")[name]
    done = subprocess.run(["/system/bin/getprop", name], capture_output=True, text=True, check=False)
    assert done.stdout == f"{expected}\n", done.stderr


def first_line(process: subprocess.Popen, seconds: float) -> str:
    with selectors.DefaultSelector() as waiting:
        waiting.register(process.stdout, selectors.EVENT_READ)
        return process.stdout.readline() if waiting.select(seconds) else ""


def test_the_idle_process_is_small(android_environment):
    measure = load("kd_measure", "tools/measure.py")
    command = ["platform/start.sh", MAIN, "--stay"]
    options = {"cwd": ROOT, "env": android_environment, "stdout": subprocess.PIPE, "text": True}
    # start.sh becomes app_process64, so this process is the one measured.
    with subprocess.Popen(command, **options) as process:
        try:
            assert first_line(process, 60) == f"{LINE}\n"
            found = measure.measure(process.pid, 3.0)
            status = Path(f"/proc/{process.pid}/status").read_text()
        finally:
            process.kill()
    # Without this the figure is up to 13 MB higher on some starts and not on others (T58).
    assert "THP_enabled:\t0\n" in status
    memory = found["memory_mb"]
    assert memory["own_dirty"] < OWN_LIMIT_MB, memory
