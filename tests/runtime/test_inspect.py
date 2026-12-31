"""`kite-droid install` for real: packages read by `Inspect` and compiled by dex2oat, each in its box, and
what was installed started. Packages are built and signed here with keys that are thrown away; the ten real
apps are installed too where they were downloaded (tests/apps/fetch.py)."""

import importlib.util
import os
import signal
import subprocess
import sys
import textwrap
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "host"), str(ROOT / "tools")]

import boxed
from kitedroid import box, install, library, toolbox
from kitedroid.paths import Problem

pytestmark = pytest.mark.in_android
NAME = "org.kitedroid.hello"
CACHE = ROOT / "cache/apps"


def builder():
    spec = importlib.util.spec_from_file_location("build_for_installing", ROOT / "tests/apps/build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BUILD = builder()


def parts_of(environment: dict) -> toolbox.Parts:
    return toolbox.Parts(
        Path("/system"),
        Path("/apex"),
        Path(environment["KD_PREPARED"]),
        Path(environment["CLASSPATH"]),
        Path(environment["KD_NATIVE"]),
    )


@pytest.fixture(scope="module")
def tools(android_environment) -> toolbox.Toolbox:
    return toolbox.Toolbox(parts_of(android_environment), "en", change=boxed.for_a_container)


@pytest.fixture
def apps(tmp_path) -> library.Library:
    return library.Library(tmp_path / "apps")


@pytest.fixture(scope="module")
def made(tmp_path_factory) -> dict[str, Path]:
    """The packages, built once."""
    folder = tmp_path_factory.mktemp("packages")
    ours, theirs = BUILD.new_key(folder / "ours.p12"), BUILD.new_key(folder / "theirs.p12")

    def build(label: str, **more) -> Path:
        return BUILD.build("hello", folder, signed_name=label, key=more.pop("key", ours), **more)

    found = {
        "one": build("one", version=2),
        "two": build("two", version=3),
        "older": build("older", version=1),
        "stranger": build("stranger", version=3, key=theirs),
        "arm": build("arm", version=3, more={"lib/arm64-v8a/libx.so": b"\x7fELF arm"}),
        "unsigned": build("unsigned", version=3, sign_it=False),
        "debug": build(
            "debug", version=3, key=BUILD.new_key(folder / "debug.p12", "Android Debug, O=Android")
        ),
        "split": BUILD.build_split("config.en", NAME, folder, ours, version=2),
        "key": ours,
    }
    changed = bytearray(found["two"].read_bytes())
    # Inside the first entry, the manifest: the signature no longer fits.
    changed[200] ^= 0xFF
    (folder / "changed.apk").write_bytes(changed)
    (folder / "broken.apk").write_bytes(found["two"].read_bytes()[:3000])
    bundle = folder / "bundle.apks"
    with zipfile.ZipFile(bundle, "w") as zip_file:
        zip_file.write(found["one"], "base.apk")
        zip_file.write(found["split"], "split_config.en.apk")
    return {**found, "changed": folder / "changed.apk", "broken": folder / "broken.apk", "bundle": bundle}


def put(apps, tools, file: Path, seen: list | None = None) -> str | None:
    def confirm(summary) -> bool:
        if seen is not None:
            seen.append(summary)
        return True

    return install.install(file, apps, tools, confirm)


def starts(apps, app: str, tools: toolbox.Toolbox, scratch: Path) -> str:
    """Starts the installed app in its box, up to the end of its `Application.onCreate`."""
    version = apps.current(app)
    description = boxed.in_the_container(
        app, apps.folder(app) / "data", package=library.package_files(version)
    )
    command = [*box.RUNTIME, "org.kitedroid.Main", "--app", f"/data/app/{app}", "--until", "application"]
    out = scratch / "started.txt"
    with out.open("wb") as said:
        running = box.start(
            description, command, change=boxed.for_a_container, stdout=said, stderr=subprocess.STDOUT
        )
        try:
            code = running.process.wait(60)
        finally:
            running.close()
    text = out.read_text(errors="replace")
    assert code == 0, text
    return text


def test_an_installed_app_starts(apps, tools, made, tmp_path):
    seen = []
    assert put(apps, tools, made["one"], seen) == NAME
    assert seen[0].label and seen[0].version_name == "1.0"
    assert "android.permission.CAMERA" in seen[0].permissions and seen[0].signer == "new app"
    assert not seen[0].debug_key
    version = apps.current(NAME)
    assert {"base.apk", "oat/x86_64/base.odex"} <= set(library.package_files(version))
    assert f"started {NAME}" in starts(apps, NAME, tools, tmp_path)


def test_a_bundle_is_installed_and_starts(apps, tools, made, tmp_path):
    assert put(apps, tools, made["bundle"]) == NAME
    assert "split_1.apk" in library.package_files(apps.current(NAME))
    assert f"started {NAME}" in starts(apps, NAME, tools, tmp_path)


@pytest.mark.parametrize(
    "file, words",
    [
        ("broken", "not a whole zip"),
        ("changed", "signed|broken"),
        ("unsigned", "not signed"),
        ("stranger", "somebody else"),
        ("older", "older than"),
        ("arm", "only for ARM"),
    ],
)
def test_what_is_refused_leaves_the_old_version_working(apps, tools, made, tmp_path, file, words):
    put(apps, tools, made["one"])
    before = apps.current(NAME)
    with pytest.raises(Problem, match=words):
        put(apps, tools, made[file])
    assert apps.current(NAME) == before
    assert not (apps.apps / ".incoming").exists() or not list((apps.apps / ".incoming").iterdir())
    assert f"started {NAME}" in starts(apps, NAME, tools, tmp_path)


def test_a_newer_version_replaces_it_and_a_debug_key_is_told(apps, tools, made, tmp_path):
    put(apps, tools, made["one"])
    put(apps, tools, made["two"])
    assert apps.info(NAME)["version_code"] == 3
    other = library.Library(tmp_path / "other")
    seen = []
    put(other, tools, made["debug"], seen)
    assert seen[0].debug_key


def test_a_full_disk_leaves_the_old_version(tools, made, tmp_path):
    disk = Path("/tiny")
    if not disk.is_dir():
        pytest.skip("no small disk: tools/kd test gives one")
    apps = library.Library(disk / "apps")
    try:
        put(apps, tools, made["one"])
        before = apps.current(NAME)
        filler = disk / "filler"
        free = os.statvfs(disk)
        filler.write_bytes(bytes(free.f_bavail * free.f_frsize - 20 * 1024))
        with pytest.raises(Problem, match="not enough room"):
            put(apps, tools, made["two"])
        filler.unlink()
        assert apps.current(NAME) == before
        assert f"started {NAME}" in starts(apps, NAME, tools, tmp_path)
    finally:
        for name in ("apps", "filler"):
            if (disk / name).is_dir():
                library.erase(disk / name)
            else:
                (disk / name).unlink(missing_ok=True)


KILLED = """
import os, signal, sys
from pathlib import Path
sys.path[:0] = [{host!r}, {tools!r}, {here!r}]
import boxed
from kitedroid import box, install, library, toolbox
from test_inspect import parts_of

stage = sys.argv[1]
tool = toolbox.Toolbox(parts_of(os.environ), change=boxed.for_a_container)
def die(*a, **k):
    os.kill(os.getpid(), signal.SIGKILL)
if stage == "compiling":
    real = box.start
    def start(description, command, *a, **k):
        running = real(description, command, *a, **k)
        if command[0] == toolbox.DEX2OAT:
            die()
        return running
    box.start = start
if stage in ("before the swap", "between the swaps"):
    real = library.Library._point
    def point(self, link, target):
        if stage == "before the swap" or link.name == "current":
            die()
        return real(self, link, target)
    library.Library._point = point
install.install(Path(sys.argv[2]), library.Library(Path(sys.argv[3])), tool, lambda s: True)
"""


@pytest.mark.parametrize("stage", ["compiling", "before the swap", "between the swaps"])
def test_killed_half_way_the_old_version_still_starts(
    apps, tools, made, tmp_path, android_environment, stage
):
    put(apps, tools, made["one"])
    apps.started(NAME, apps.current(NAME))
    before = apps.current(NAME)
    script = textwrap.dedent(KILLED).format(
        host=str(ROOT / "host"), tools=str(ROOT / "tools"), here=str(Path(__file__).parent)
    )
    done = subprocess.run(
        [sys.executable, "-c", script, stage, str(made["two"]), str(apps.apps)],
        env=android_environment,
        capture_output=True,
        timeout=200,
        check=False,
    )
    assert done.returncode == -signal.SIGKILL, done.stderr.decode()
    assert apps.current(NAME) == before
    assert f"started {NAME}" in starts(apps, NAME, tools, tmp_path)
    # And the next install clears up and goes through.
    assert put(apps, tools, made["two"]) == NAME
    assert apps.info(NAME)["version_code"] == 3


def real_apps() -> list[Path]:
    return sorted(CACHE.glob("*.apk"))


@pytest.mark.parametrize("apk", real_apps(), ids=lambda p: p.name)
def test_the_ten_real_apps_install(apps, tools, apk, tmp_path):
    seen = []
    app = put(apps, tools, apk, seen)
    assert app and seen[0].label
    assert "oat/x86_64/base.odex" in library.package_files(apps.current(app))
