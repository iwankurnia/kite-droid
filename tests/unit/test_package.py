"""packaging/package.py and install.sh on a made-up build: what goes in, where, and that the same sources give
the same bytes (M10.2)."""

import hashlib
import importlib.util
import re
import subprocess
import tarfile
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("kd_package", ROOT / "packaging/package.py")
package = importlib.util.module_from_spec(spec)
spec.loader.exec_module(package)

BUILT = (
    "build/kite-droid.jar",
    "build/native/libkd_bridge.so",
    "build/native/libkd_bridge_fixture.so",
    "build/bridge/kd_host",
    "build/bridge/libkd_media.so",
    "build/bridge/licenses/opus-COPYING",
)


def put(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture
def copy(tmp_path) -> Path:
    """A repository with a build in it, and an Android beside it."""
    root = tmp_path / "root"
    for name in (*BUILT, "LICENSE", "host/kite-droid", "host/kitedroid/cli.py", "packaging/NOTICE"):
        put(root / name, f"ours: {name}\n")
    (root / "host/kite-droid").chmod(0o755)
    for folder in ("packaging/archive", "packaging/completions", "packaging/systemd", "packaging/apparmor"):
        for file in (ROOT / folder).iterdir():
            put(root / folder / file.name, file.read_text())
    put(root / "cache/android/system/framework/framework.jar", "Android's own\n")
    # The two pinned files that are read, made up too.
    put(root / "cache/downloads/ffmpeg-7.1.tar.xz", "FFmpeg's source\n")
    (root / "cache/downloads/r8.jar").parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(root / "cache/downloads/r8.jar", "w") as jar:
        jar.writestr("LICENSE", "D8's notice\n")
    pins = ""
    for name, file in (("ffmpeg", "ffmpeg-7.1.tar.xz"), ("r8", "r8.jar")):
        digest = hashlib.sha256((root / "cache/downloads" / file).read_bytes()).hexdigest()
        pins += f'[{name}]\nfile = "{file}"\nsha256 = "{digest}"\n'
    put(root / "platform/pins.toml", pins)
    for pattern in package.FFMPEG_BUILD:
        if pattern != "platform/pins.toml":
            put(root / pattern.replace("*.[ch]", "decode.c"), f"ours: {pattern}\n")
    return root


def test_each_file_has_its_place_and_tests_files_stay_out(copy):
    places = package.contents(copy)
    assert places["lib/kite-droid.jar"] == "build/kite-droid.jar"
    assert places["lib/bridge/kd_host"] == "build/bridge/kd_host"
    assert places["doc/licenses/opus-COPYING"] == "build/bridge/licenses/opus-COPYING"
    assert places["install.sh"] == "packaging/archive/install.sh"
    assert not any("fixture" in place for place in places)


def test_a_file_of_androids_stops_it(copy):
    put(copy / "build/native/libkd_bridge.so", "Android's own\n")
    with pytest.raises(package.Problem, match="Android's files"):
        package.contents(copy)


def test_the_same_sources_give_the_same_bytes(copy, tmp_path):
    made = []
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
        (made_one,) = package.archive(tmp_path / name, 1000, copy)
        made.append(made_one.read_bytes())
        (copy / "LICENSE").touch()
    assert made[0] == made[1]
    with tarfile.open(tmp_path / "one" / f"{package.TOP}.tar.xz") as tar:
        program = tar.getmember(f"{package.TOP}/lib/bridge/kd_host")
        assert (program.mode, program.mtime, program.uid) == (0o755, 1000, 0)


def test_install_and_remove_under_a_folder_of_ones_own(copy, tmp_path):
    top = package.stage(tmp_path / "stage", copy)
    prefix = tmp_path / "home/.local"
    install = ["sh", str(top / "install.sh"), "--prefix", str(prefix)]
    subprocess.run(install, check=True)
    assert (prefix / "bin/kite-droid").resolve() == prefix / "lib/kite-droid/host/kite-droid"
    unit = (prefix / "lib/systemd/user/kite-droidd.service").read_text()
    assert f"PYTHONPATH={prefix}/lib/kite-droid/host" in unit
    kept = tmp_path / "home/.local/share/kite-droid/apps/an.app"
    kept.mkdir(parents=True)
    subprocess.run([*install, "--remove"], check=True, capture_output=True)
    assert kept.is_dir()
    left = [path for path in prefix.rglob("*") if not path.is_dir() and kept not in path.parents]
    assert left == []


def install(top, prefix, *words):
    command = ["sh", str(top / "install.sh"), "--prefix", str(prefix), *words]
    return subprocess.run(command, check=False, capture_output=True, text=True)


def test_a_newer_version_leaves_nothing_of_the_older(copy, tmp_path):
    top, prefix = package.stage(tmp_path / "stage", copy), tmp_path / "local"
    assert install(top, prefix).returncode == 0
    old = [prefix / "lib/kite-droid/host/kitedroid/old.py", prefix / "share/doc/kite-droid/old"]
    for file in old:
        put(file, "of the older version\n")
    assert install(top, prefix).returncode == 0
    assert not any(file.exists() for file in old)
    assert (prefix / "lib/kite-droid/kite-droid.jar").is_file()


@pytest.mark.parametrize("words", [[], ["--remove"]])
def test_a_folder_that_is_not_ours_is_left_alone(copy, tmp_path, words):
    top, prefix = package.stage(tmp_path / "stage", copy), tmp_path / "local"
    theirs = [prefix / "lib/kite-droid/theirs", prefix / "share/doc/kite-droid/theirs"]
    for file in theirs:
        put(file, "someone else's\n")
    done = install(top, prefix, *words)
    assert done.returncode == 1 and "not kite-droid's" in done.stderr
    assert all(file.is_file() for file in theirs)
    assert not (prefix / "bin").exists()


@pytest.mark.parametrize("name", ["a b", "a|b", "a&b", "a%h", "a\\b", "a\nb", 'a"b', "é"])
def test_a_prefix_that_the_service_could_misread_is_refused(copy, tmp_path, name):
    top = package.stage(tmp_path / "stage", copy)
    done = install(top, tmp_path / name)
    assert done.returncode == 2 and "may hold only letters" in done.stderr
    assert not (tmp_path / name).exists()


def test_completions_name_the_commands_that_there_are():
    source = (ROOT / "host/kitedroid/cli.py").read_text()
    commands = set(re.findall(r'add\("([a-z-]+)"', source)) - {"login", "wake"}
    assert commands
    for file in (ROOT / "packaging/completions").iterdir():
        said = re.search(r"run stop [a-z -]+settings", file.read_text())[0]
        assert set(said.split()) == commands, file.name


def test_ffmpegs_source_goes_beside_the_packages(copy, tmp_path):
    source, build = package.ffmpeg_source(tmp_path, 1000, copy)
    pinned = package.pin("ffmpeg", copy)["sha256"]
    assert hashlib.sha256(source.read_bytes()).hexdigest() == pinned
    with tarfile.open(build) as tar:
        names = {name.partition("/")[2] for name in tar.getnames()}
    assert {"tools/container/build-media.sh", "bridge/Makefile", "bridge/media/decode.c"} <= names
    put(copy / "cache/downloads/ffmpeg-7.1.tar.xz", "another\n")
    with pytest.raises(package.Problem, match="pinned"):
        package.ffmpeg_source(tmp_path, 1000, copy)


def test_microg_is_a_second_package_of_the_pinned_files_only(copy, tmp_path):
    files = tmp_path / "microg"
    files.mkdir()
    with zipfile.ZipFile(files / "GmsCore.apk", "w") as apk:
        apk.writestr("AndroidManifest.xml", "made up")
    put(copy / "packaging/microg/pins.toml", 'version = "1.2"\n')
    with pytest.raises(package.Problem, match="names no files"):
        package.microg_files(files, copy)
    digest = hashlib.sha256((files / "GmsCore.apk").read_bytes()).hexdigest()
    entry = f'[[file]]\nname = "GmsCore.apk"\nsha256 = "{digest}"\n'
    put(copy / "packaging/microg/pins.toml", f'version = "1.2"\n{entry}')
    (tmp_path / "out").mkdir()
    main, alone = package.archive(tmp_path / "out", 1000, copy, files)
    assert alone.name == "kite-droid-microg-1.2.tar.xz"
    with tarfile.open(main) as tar:
        assert f"{package.TOP}/microg/GmsCore.apk" in tar.getnames()
        tar.extractall(tmp_path / "unpacked", filter="data")
    for words, there in ((["--without-microg"], False), ([], True)):
        prefix = tmp_path / f"prefix{there}"
        top = tmp_path / "unpacked" / package.TOP
        subprocess.run(["sh", str(top / "install.sh"), "--prefix", str(prefix), *words], check=True)
        assert (prefix / "lib/kite-droid/microg/GmsCore.apk").is_file() == there
    put(files / "other.apk", "not pinned\n")
    with pytest.raises(package.Problem, match="pinned are"):
        package.microg_files(files, copy)


def test_none_of_our_own_programs_is_left_out():
    """A folder that the licence list does not name would be missing from every package, silently."""
    ours = [path for top in ("host", "platform") for path in (ROOT / top).rglob("*") if path.is_file()]
    names = [path.relative_to(ROOT).as_posix() for path in ours if path.suffix != ".pyc"]
    assert [name for name in names if not package.licences().licence_of(name)] == []
