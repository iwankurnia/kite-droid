"""A real app starts: our own, from tests/apps/hello. And what is no app, or a hostile one, is turned away
with one line."""

import functools
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.in_android

MAIN = "org.kitedroid.Main"
NAME = "org.kitedroid.hello"
# What the Java tests that press on the app have in common.
DRIVEN = ROOT / "tests/runtime/screens/Driven.java"
FOLDERS = [Path("/data/user/0"), Path("/data/user_de/0"), Path("/data/app-lib")]


@functools.cache
def builder():
    """tests/apps/build.py."""
    spec = importlib.util.spec_from_file_location("build_test_apps", ROOT / "tests/apps/build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def hello(tmp_path_factory) -> Path:
    return builder().build("hello", tmp_path_factory.mktemp("hello"))


def forget() -> None:
    """What an app left behind: all tests of one run share the container's /data."""
    for folder in FOLDERS:
        shutil.rmtree(folder / NAME, ignore_errors=True)


@dataclass
class Started:
    code: int
    printed: str
    complaints: str
    log: list[str]


def start(environment: dict[str, str], folder: Path, apk: Path, until: str = "application") -> Started:
    """What `kd run APP.apk --until UNTIL` runs, with the log at the level it shows by default."""
    every = folder / "all.log"
    command = [sys.executable, "platform/logd.py", "--level", "W", "--file", str(every), "--"]
    command += ["platform/start.sh", MAIN, "--app", str(apk), "--until", until]
    done = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=120,
        check=False,
    )
    return Started(done.returncode, done.stdout, done.stderr, every.read_text().splitlines())


@pytest.fixture(scope="module")
def started(android_environment, hello, tmp_path_factory) -> Started:
    forget()
    return start(android_environment, tmp_path_factory.mktemp("started"), hello)


def test_the_app_starts(started):
    assert started.code == 0, started.complaints
    assert re.fullmatch(rf"kite-droid: started {NAME} in \d+ ms\n", started.printed), started.printed


def test_the_first_screen_is_resumed(android_environment, hello, tmp_path):
    forget()
    done = start(android_environment, tmp_path, hello, "screen")
    assert done.code == 0, done.complaints
    lines = rf"kite-droid: started {NAME} in \d+ ms\nkite-droid: first screen resumed in \d+ ms\n"
    assert re.fullmatch(lines, done.printed), done.printed
    # Android's graphics library looks once, by both its names, for a display server that is not there, and
    # the window goes on without a surface. ScreensTest looks that no render thread runs.
    looks = [line for line in done.log if "surfaceflinger" in line.lower()]
    assert len(looks) <= 4 and all("waitForService" in line for line in looks), done.log


def test_the_first_screen_is_drawn(android_environment, hello, tmp_path):
    """What it shows is read in tests/apps, in the desktop's image: there is no OCR here."""
    forget()
    picture = tmp_path / "hello.png"
    command = ["platform/start.sh", MAIN, "--app", str(hello), "--picture", str(picture)]
    done = subprocess.run(
        command, cwd=ROOT, env=android_environment, capture_output=True, text=True, timeout=120, check=False
    )
    assert done.returncode == 0, done.stderr
    lines = rf"kite-droid: started {NAME} in \d+ ms\nkite-droid: first screen resumed in \d+ ms\n"
    lines += r"kite-droid: picture drawn in \d+ ms\nkite-droid: own memory [\d.]+ MB\n"
    assert re.fullmatch(lines, done.stdout), done.stdout
    data = picture.read_bytes()
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    # The screen's size, as PNG's first block says it; and more than one flat colour, which is some 3 kB.
    assert (int.from_bytes(data[16:20]), int.from_bytes(data[20:24])) == (600, 1000)
    assert len(data) > 8000, len(data)


def test_provider_then_application_then_started(started):
    def at(line: str) -> int:
        assert line in started.log, "\n".join(started.log[-40:])
        return started.log.index(line)

    provider = at("I hello: provider")
    application = at("I hello: application: Hello from kite-droid")
    assert provider < application < at(f"I kite-droid: started {NAME}")


def test_every_stage_is_logged_in_order(started):
    found = [re.fullmatch(r"I kite-droid: stage ([\w -]+): [\d.]+ ms", line) for line in started.log]
    assert [match[1] for match in found if match] == [
        # prepare: the same for every app
        "stand-in services",
        "sound",
        "cameras",
        "shared settings block",
        "compatibility rules",
        "graphics",
        "activity thread",
        "screen configuration",
        "mainline modules",
        "key store provider",
        "features",
        "fonts",
        # bind: this app
        "package",
        "bind data",
        "loaded apk",
        "instrumentation",
        "application",
        "providers",
        "onCreate",
    ]


def test_settings_saved_from_a_second_thread(started):
    """T11: without the main thread's handler the app stops here."""
    assert "I hello: saved from a second thread: true" in started.log
    assert "I hello: told of greeting on the main thread: true" in started.log
    assert not [line for line in started.log if "FATAL EXCEPTION" in line]


def inside(environment: dict, apk: Path, tests: str, *words: str) -> str:
    """Java tests that run inside Android beside the app, in a process of their own."""
    forget()
    command = [sys.executable, "platform/logd.py", "--level", "E", "--", "platform/start.sh"]
    done = subprocess.run(
        [*command, tests, *words],
        cwd=ROOT,
        env={**environment, "KD_TEST_APK": str(apk)},
        capture_output=True,
        text=True,
        errors="replace",
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr[-6000:]
    return done.stdout


def test_what_android_tells_the_app(java_in_android, hello, tmp_path):
    environment = java_in_android([ROOT / "tests/runtime/app/AppTest.java"], tmp_path)
    inside(environment, hello, "org.kitedroid.Runner", "", "org.kitedroid.start.AppTest")


def test_screens_follow_android(java_in_android, hello, tmp_path):
    environment = java_in_android([DRIVEN, ROOT / "tests/runtime/screens/ScreensTest.java"], tmp_path)
    inside(environment, hello, "org.kitedroid.screens.ScreensTest", "")


def test_windows_follow_android(java_in_android, hello, tmp_path):
    environment = java_in_android([DRIVEN, ROOT / "tests/runtime/window/WindowsTest.java"], tmp_path)
    inside(environment, hello, "org.kitedroid.window.WindowsTest", "")


def remade(apk: Path, out: Path, change) -> Path:
    """The same package with its parts changed and the signature left as it was."""
    with zipfile.ZipFile(apk) as source, zipfile.ZipFile(out, "w") as target:
        for entry in source.infolist():
            target.writestr(entry, change(entry.filename, source.read(entry)))
    return out


def one_entry(name: str):
    def make(_: Path, out: Path) -> Path:
        with zipfile.ZipFile(out, "w") as archive:
            archive.writestr(name, "x")
        return out

    return make


def changed(part: str, how):
    return lambda apk, out: remade(apk, out, lambda name, data: how(data) if name == part else data)


def written(data):
    def make(apk: Path, out: Path) -> Path:
        out.write_bytes(data(apk.read_bytes()))
        return out

    return make


NOT_A_PACKAGE = {
    "noise": written(lambda _: os.urandom(4000)),
    "text": written(lambda _: b"hello\n"),
    "nothing": written(lambda _: b""),
    "cut off": written(lambda whole: whole[: len(whole) // 2]),
    "no manifest": one_entry("readme.txt"),
    "manifest of zeros": changed("AndroidManifest.xml", lambda _: b"\0" * 64),
    "manifest cut off": changed("AndroidManifest.xml", lambda data: data[: len(data) // 2]),
    "changed after signing": changed("classes.dex", lambda data: data + b"x"),
    "signature gone": lambda apk, out: remade(apk, out, lambda _, data: data),
}


def turned_away(done: Started, status: int) -> str:
    """One line of ours and no trace of where Android was: gives the line."""
    assert done.code == status, done.complaints
    assert done.printed == ""
    ours = [line for line in done.complaints.splitlines() if line.startswith("kite-droid: ")]
    assert len(ours) == 1, done.complaints
    assert not re.search(r"\bat [\w.$]+\(", done.complaints), done.complaints
    return ours[0]


@pytest.mark.parametrize("kind", NOT_A_PACKAGE)
def test_what_is_no_package_ends_with_one_line(android_environment, hello, tmp_path, kind):
    file = NOT_A_PACKAGE[kind](hello, tmp_path / "bad.apk")
    line = turned_away(start(android_environment, tmp_path, file), 4)
    assert line.startswith("kite-droid: cannot start this file: "), line


def renamed(old: str, new: str):
    """A change of the compiled manifest, made before signing. Same length, so the offsets in it stay."""
    assert len(old) == len(new)

    def change(manifest: bytes) -> bytes:
        for encoding in ("utf-16-le", "utf-8"):
            manifest = manifest.replace(old.encode(encoding), new.encode(encoding))
        assert new.encode("utf-16-le") in manifest or new.encode() in manifest
        return manifest

    return change


def everything_in(folders: list[Path]) -> set[Path]:
    return {path for folder in folders if folder.is_dir() for path in folder.iterdir()}


@pytest.mark.parametrize(
    "name",
    [
        "org/kitedroid.hello",
        "../../../data.hello",
        "/data/local/x.hello",
        # Android lets two dots pass in a name. We do not.
        "org..itedroid.hello",
        "org.kitedroid.hell\n",
    ],
)
def test_a_hostile_package_name(android_environment, tmp_path, name):
    apk = builder().build("hello", tmp_path, manifest=renamed(NAME, name))
    before = everything_in([Path("/data"), *FOLDERS])
    line = turned_away(start(android_environment, tmp_path, apk), 4)
    assert name.strip() not in line
    assert everything_in([Path("/data"), *FOLDERS]) == before


def test_an_app_that_cannot_start(android_environment, tmp_path):
    apk = builder().build("hello", tmp_path, manifest=renamed("HelloApp", "HelloApq"))
    forget()
    line = turned_away(start(android_environment, tmp_path, apk), 5)
    assert line.startswith("kite-droid: the app stopped at the stage 'application': "), line
    assert "ClassNotFoundException" in line and "HelloApq" in line, line
