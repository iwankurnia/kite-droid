"""The desktop side of installing, with a stand-in for what runs in the box: what it checks of the answers,
which parts of a bundle it takes, the rules for updates, and that nothing changes when one fails."""

import contextlib
import errno
import fcntl
import json
import os
import struct
import sys
import zipfile
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "host"))

from kitedroid import bundles, cli, inspected, install, library
from kitedroid.paths import Problem

APP = "org.example.app"
ONE, TWO = "a" * 64, "b" * 64


def part(split=None, version=1, signers=(ONE,), past=(), abis=(), package=APP, debug=False) -> dict:
    return {
        "package": package,
        "version_code": version,
        "split": split,
        "signers": list(signers),
        "past_signers": list(past),
        "debug_key": debug,
        "abis": list(abis),
    }


def app(**more) -> dict:
    said = {"label": "Example", "version_name": "1.0", "min_sdk": 30, "target_sdk": 35}
    said |= {"labels": {}, "category": -1, "splash": 0}
    said |= {"opens": [], "edits": [], "sends": [], "sends_many": [], "links": []}
    return {**said, "permissions": ["android.permission.CAMERA"], "features": [], **more}


class Box:
    """Says what a test wants `Inspect` to say, and writes what the real ones would."""

    class parts:
        version = "abc"

    language = "de-DE"

    def __init__(self, *parts: dict, app_said: dict | None = None, fail: str = "") -> None:
        self.said = {"runtime_sdk": 37, "parts": list(parts), "app": app_said or app()}
        self.fail = fail
        self.compiled = []

    def inspect(self, apks, out):
        for name in ("48", "symbolic"):
            (out / f"icon-{name}.png").write_bytes(png(48, 48))
        return inspected.check(inspected.answer(inspected.MARK + json.dumps(self.said).encode()), len(apks))

    def unpack(self, apks, out):
        (out / "libx.so").write_bytes(b"x")

    def compile(self, app_id, apk, out):
        if self.fail:
            raise OSError(errno.ENOSPC, "full") if self.fail == "full" else Problem(self.fail)
        (out / "base.odex").write_bytes(b"odex")
        (out / "base.vdex").write_bytes(b"vdex")
        self.compiled.append(app_id)


@pytest.fixture
def apps(tmp_path) -> library.Library:
    return library.Library(tmp_path / "apps")


def package(tmp_path, name="a.apk", content=b"one") -> Path:
    file = tmp_path / name
    with zipfile.ZipFile(file, "w") as zip_file:
        zip_file.writestr("AndroidManifest.xml", content)
    return file


def put(tmp_path, apps, toolbox, yes=True, file=None):
    return install.install(file or package(tmp_path), apps, toolbox, lambda summary: yes)


def snapshot(apps) -> dict:
    """Every file under the apps' folder, for "nothing changed"."""
    found = {}
    for path in sorted(apps.apps.rglob("*")):
        if path.name in (".lock", ".incoming"):
            continue
        key = str(path.relative_to(apps.apps))
        found[key] = os.readlink(path) if path.is_symlink() else path.read_bytes() if path.is_file() else ""
    return found


def test_an_app_is_installed_with_its_code_and_what_is_known_of_it(tmp_path, apps):
    assert put(tmp_path, apps, Box(part(abis=("x86_64",)))) == APP
    version = apps.current(APP)
    assert set(library.package_files(version)) == {
        "base.apk", "lib/x86_64/libx.so", "oat/x86_64/base.odex", "oat/x86_64/base.vdex"
    }  # fmt: skip
    info = apps.info(APP)
    wanted = ("Example", 1, [ONE], "abc")
    assert tuple(info[key] for key in ("label", "version_code", "signers", "android")) == wanted
    assert (version / "base.apk").stat().st_mode & 0o777 == 0o444
    assert apps.installed() == [APP]


def test_saying_no_changes_nothing(tmp_path, apps):
    assert put(tmp_path, apps, Box(part()), yes=False) is None
    assert apps.installed() == [] and snapshot(apps) == {}


def test_the_person_is_shown_who_signed_and_what_it_asks(tmp_path, apps):
    seen = []
    install.install(package(tmp_path), apps, Box(part(debug=True)), seen.append)
    assert (seen[0].signer, seen[0].debug_key) == ("new app", True)
    assert seen[0].permissions == ("android.permission.CAMERA",)


@pytest.mark.parametrize(
    "update, words",
    [
        (part(signers=(TWO,), version=2), "signed by somebody else"),
        (part(version=1), ""),
        (part(signers=(TWO,), past=(ONE,), version=2), ""),
    ],
    ids=["other signer", "same version", "handed on"],
)
def test_who_may_replace_an_app(tmp_path, apps, update, words):
    put(tmp_path, apps, Box(part()))
    before = snapshot(apps)
    if words:
        with pytest.raises(Problem, match=words):
            put(tmp_path, apps, Box(update))
        assert snapshot(apps) == before
    else:
        assert put(tmp_path, apps, Box(update)) == APP


def test_an_older_version_is_refused(tmp_path, apps):
    put(tmp_path, apps, Box(part(version=5)))
    before = snapshot(apps)
    with pytest.raises(Problem, match="older than the installed 5"):
        put(tmp_path, apps, Box(part(version=4)))
    assert snapshot(apps) == before


@pytest.mark.parametrize(
    "abis, words",
    [(("arm64-v8a", "armeabi-v7a"), "only for ARM"), (("x86",), "no code for this computer")],
)
def test_code_that_this_processor_cannot_run_is_refused(tmp_path, apps, abis, words):
    with pytest.raises(Problem, match=words):
        put(tmp_path, apps, Box(part(abis=abis)))
    assert snapshot(apps) == {}


def test_a_newer_android_is_refused(tmp_path, apps):
    with pytest.raises(Problem, match="newer Android"):
        put(tmp_path, apps, Box(part(), app_said=app(min_sdk=99)))


@pytest.mark.parametrize("fault", ["full", "the app's code could not be prepared"])
def test_a_failure_leaves_the_old_version(tmp_path, apps, fault):
    put(tmp_path, apps, Box(part()))
    before = snapshot(apps)
    with pytest.raises(Problem, match="not enough room" if fault == "full" else "prepared"):
        put(tmp_path, apps, Box(part(version=2), fail=fault))
    assert snapshot(apps) == before


def test_the_old_version_stays_until_the_new_one_has_started(tmp_path, apps):
    put(tmp_path, apps, Box(part()))
    first = apps.current(APP)
    apps.started(APP, apps.current(APP))
    put(tmp_path, apps, Box(part(version=2)))
    # Never started, so a third does not take the first one's place as the one to go back to.
    put(tmp_path, apps, Box(part(version=3)))
    previous = apps.folder(APP) / "previous"
    assert previous.resolve() == first.resolve()
    assert len(list((apps.folder(APP) / "versions").iterdir())) == 2
    apps.started(APP, apps.current(APP))
    assert not previous.is_symlink()
    assert len(list((apps.folder(APP) / "versions").iterdir())) == 1


def test_what_a_killed_install_left_is_removed_and_data_is_kept(tmp_path, apps):
    put(tmp_path, apps, Box(part()))
    (apps.folder(APP) / "data").mkdir()
    (apps.folder(APP) / "data/mine").write_text("kept")
    (apps.folder(APP) / "versions/half").mkdir()
    (apps.apps / ".incoming/dead").mkdir(parents=True)
    fresh = apps.folder("org.example.never") / "versions/half"
    fresh.mkdir(parents=True)
    with apps.locked():
        apps.clean()
    assert not (apps.apps / ".incoming").exists() and not fresh.parent.parent.exists()
    assert len(list((apps.folder(APP) / "versions").iterdir())) == 1
    assert (apps.folder(APP) / "data/mine").read_text() == "kept"


def test_remove_takes_the_app_and_its_data(tmp_path, apps):
    put(tmp_path, apps, Box(part()))
    locked = apps.folder(APP) / "data/sealed"
    locked.mkdir(parents=True)
    (locked / "file").write_text("x")
    locked.chmod(0)
    (apps.folder(APP) / "data/out").symlink_to(tmp_path)
    apps.remove(APP)
    assert apps.installed() == [] and tmp_path.exists() and not apps.folder(APP).exists()
    with pytest.raises(Problem, match="not installed"):
        apps.remove(APP)


@pytest.mark.parametrize(
    "change",
    [
        {"package": "../../x"},
        {"package": "nodots"},
        {"version_code": "1"},
        {"version_code": True},
        {"version_code": -1},
        {"signers": []},
        {"signers": ["zz"]},
        {"split": "a/b"},
        {"abis": ["x" * 40]},
        {"debug_key": "no"},
    ],
    ids=str,
)
def test_no_field_of_the_answer_is_believed(tmp_path, apps, change):
    with pytest.raises(Problem):
        put(tmp_path, apps, Box({**part(), **change}))
    assert snapshot(apps) == {}


@pytest.mark.parametrize(
    "change",
    [{"label": 3}, {"permissions": ["a b"]}, {"permissions": ["p"] * 1001}, {"min_sdk": None}],
    ids=str,
)
def test_no_field_of_the_app_is_believed(tmp_path, apps, change):
    with pytest.raises(Problem):
        put(tmp_path, apps, Box(part(), app_said=app(**change)))


def test_control_characters_never_reach_the_person():
    assert inspected.printable("a\x1b[31m\u202eb\n") == "a[31mb"


@pytest.mark.parametrize(
    "output",
    [b"", b"no mark", inspected.MARK + b"[1]", inspected.MARK + b"{", inspected.MARK + b"[" * 100000],
)
def test_an_answer_that_is_no_answer(output):
    with pytest.raises(Problem, match="could not be checked"):
        inspected.answer(output)


def test_a_refusal_is_told(tmp_path):
    with pytest.raises(Problem, match="refused: it is not signed"):
        inspected.answer(b"noise\n" + inspected.MARK + b'{"error": "it is not signed"}\n')


def png(width: int, height: int, more: bytes = b"") -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", b"x") + chunk(b"IEND", b"") + more


def test_only_a_sound_small_picture_is_an_icon():
    assert inspected.check_icon(png(192, 192))
    for bad in (png(4000, 4000), png(0, 1), png(10, 10, b"after"), png(10, 10)[:-3], b"GIF89a", b""):
        with pytest.raises(Problem, match="icon"):
            inspected.check_icon(bad)


def parts(*splits) -> list[inspected.Part]:
    said = {"runtime_sdk": 37, "parts": [part(split) for split in splits]}
    return list(inspected.check(said, len(splits)).parts)


def test_a_bundle_gives_the_parts_for_this_computer():
    found = parts(
        "config.x86_64", None, "config.arm64_v8a", "config.de", "config.fr", "config.en",
        "config.hdpi", "config.xxhdpi", "maps", "maps.config.xhdpi",
    )  # fmt: skip
    chosen = bundles.choose(found, "de-DE")
    names = [found[n].split for n in chosen]
    wanted = ["config.x86_64", None, "config.de", "config.en", "config.hdpi", "maps", "maps.config.xhdpi"]
    assert names == wanted
    with pytest.raises(Problem, match="no base"):
        bundles.choose(parts("config.de"), "de")


def zipped(tmp_path, entries: list[tuple[str, bytes]], mode: int = 0) -> Path:
    file = tmp_path / "bundle.apks"
    with zipfile.ZipFile(file, "w") as zip_file:
        for name, data in entries:
            entry = zipfile.ZipInfo(name)
            entry.external_attr = mode << 16
            zip_file.writestr(entry, data)
    return file


@pytest.mark.parametrize(
    "entries, mode, words",
    [
        ([("../x.apk", b"")], 0, "leads out"),
        ([("/etc/x.apk", b"")], 0, "leads out"),
        ([("a\\..\\x.apk", b"")], 0, "leads out"),
        ([("a.apk", b""), ("a.apk", b"")], 0, "two files of one name"),
        ([("a.apk", b"x")], 0o120777, "holds a link"),
        ([("readme", b"")], 0, "no app"),
        ([(f"{n}.apk", b"") for n in range(101)], 0, "too many parts"),
    ],
)
@pytest.mark.filterwarnings("ignore:Duplicate name")
def test_a_bundle_that_is_refused(tmp_path, entries, mode, words):
    (tmp_path / "out").mkdir()
    with pytest.raises(Problem, match=words):
        bundles.unpack(zipped(tmp_path, entries, mode), tmp_path / "out")


def test_a_bundle_is_counted_while_it_unpacks_and_named_by_us(tmp_path):
    (tmp_path / "out").mkdir()
    file = zipped(tmp_path, [("base.apk", b"x" * 100), ("splits/b.apk", b"y" * 100)])
    with pytest.raises(Problem, match="more than an app may be"):
        bundles.unpack(file, tmp_path / "out", limit=150)
    (tmp_path / "two").mkdir()
    assert [p.name for p in bundles.unpack(file, tmp_path / "two")] == ["0.apk", "1.apk"]


def test_a_broken_zip_is_said_so(tmp_path, apps):
    broken = tmp_path / "b.apk"
    broken.write_bytes(package(tmp_path).read_bytes()[:20])
    with pytest.raises(Problem, match="not a whole zip"):
        put(tmp_path, apps, Box(part()), file=broken)


def test_a_bundle_whose_packed_bytes_are_damaged_is_refused(tmp_path):
    bundle = tmp_path / "a.apks"
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as file:
        file.writestr("base.apk", b"one and two and one and two")
    raw = bytearray(bundle.read_bytes())
    # The first packed byte: a kind of block that there is not.
    raw[30 + len("base.apk")] = 0xFF
    bundle.write_bytes(raw)
    with pytest.raises(Problem, match="broken"):
        bundles.unpack(bundle, tmp_path)


@pytest.mark.parametrize("place", [2**63 - 1, 2**64 - 1])
def test_a_bundle_whose_file_lies_nowhere_is_refused(tmp_path, place):
    """Found by tests/fuzz: the place of a file in the zip, as the larger kind of zip writes it."""
    bundle = tmp_path / "a.apks"
    entry = zipfile.ZipInfo("base.apk")
    entry.extra = struct.pack("<HHQ", 1, 8, place)
    with zipfile.ZipFile(bundle, "w") as file:
        file.writestr(entry, b"one")
    raw = bytearray(bundle.read_bytes())
    listed = raw.index(b"PK\1\2")
    raw[listed + 42 : listed + 46] = b"\xff" * 4
    bundle.write_bytes(raw)
    with pytest.raises(Problem, match="broken"):
        bundles.unpack(bundle, tmp_path)


@pytest.mark.parametrize("compression", [zipfile.ZIP_LZMA, zipfile.ZIP_BZIP2])
def test_a_bundle_packed_as_android_does_not_know_is_refused(tmp_path, compression):
    bundle = tmp_path / "a.apks"
    with zipfile.ZipFile(bundle, "w", compression) as file:
        file.writestr("base.apk", b"one")
    with pytest.raises(Problem, match="Android does not know"):
        bundles.unpack(bundle, tmp_path)


def test_a_box_may_only_hand_over_what_was_asked_for(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "base.odex").symlink_to("/etc/passwd")
    with pytest.raises(Problem):
        install._take(out, lambda n: True, tmp_path / "into")
    (tmp_path / "into/base.odex").unlink()
    (out / "other").write_text("x")
    with pytest.raises(Problem):
        install._take(out, lambda n: n == "base.odex", tmp_path / "into")


def test_a_pipe_is_not_read_for_ever(tmp_path, apps):
    pipe = tmp_path / "pipe"
    os.mkfifo(pipe)
    with pytest.raises(Problem, match="not a file"):
        put(tmp_path, apps, Box(part()), file=pipe)


def test_list_info_and_remove_from_the_command_line(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    apps = library.Library(tmp_path / "kite-droid/apps")
    put(tmp_path, apps, Box(part()))
    assert cli.main(["list"]) == 0 and capsys.readouterr().out == f"{APP}  1.0  Example\n"
    assert cli.main(["info", APP, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["version_code"] == 1
    assert cli.main(["remove", APP]) == 0 and apps.installed() == []
    capsys.readouterr()
    assert cli.main(["info", APP]) == 1 and "not installed" in capsys.readouterr().err


def test_install_does_not_go_ahead_where_nobody_can_be_asked(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert cli.main(["install", str(package(tmp_path)), "--json"]) == 1
    assert "--yes" in json.loads(capsys.readouterr().out)["error"]


def nested(folder: Path, depth: int) -> None:
    """Folders in folders, deeper than a path can be long."""
    folder.mkdir()
    inside = os.open(folder, os.O_RDONLY)
    for _ in range(depth):
        os.mkdir("d" * 100, dir_fd=inside)
        deeper = os.open("d" * 100, os.O_RDONLY, dir_fd=inside)
        os.close(inside)
        inside = deeper
    os.close(inside)


def test_nothing_an_app_leaves_behind_keeps_it_from_being_erased(tmp_path):
    folder, outside = tmp_path / "app", tmp_path / "outside"
    nested(folder, 3000)
    outside.mkdir()
    (outside / "kept").write_text("a file of the person's")
    (folder / "link").symlink_to(outside)
    (folder / "nowhere").symlink_to("/nowhere")
    os.mkfifo(folder / "pipe")
    (folder / "closed/inner").mkdir(parents=True)
    (folder / "closed/inner/file").write_text("x")
    (folder / "closed/inner").chmod(0)
    (folder / "closed").chmod(0)
    library.erase(folder)
    assert not folder.exists() and (outside / "kept").exists()
    library.erase(folder)
    (tmp_path / "link").symlink_to(outside)
    library.erase(tmp_path / "link")
    assert not (tmp_path / "link").is_symlink() and (outside / "kept").exists()


def test_a_folder_that_becomes_a_link_while_it_is_erased_is_not_followed(tmp_path, monkeypatch):
    folder, outside = tmp_path / "app", tmp_path / "outside"
    (folder / "data").mkdir(parents=True)
    outside.mkdir()
    (outside / "kept").write_text("a file of the person's")
    # The app acts at the worst moment: right after a folder was given its rights back.
    real = os.chmod

    def chmod(path, *more, **named):
        real(path, *more, **named)
        if (folder / "data").is_dir() and not (folder / "data").is_symlink():
            (folder / "data").rename(tmp_path / "away")
            (folder / "data").symlink_to(outside)

    monkeypatch.setattr(os, "chmod", chmod)
    with contextlib.suppress(OSError):
        library.erase(folder)
    assert (outside / "kept").exists()


def test_what_a_box_made_is_looked_at_where_the_box_cannot_reach_it(tmp_path, monkeypatch):
    out, secret = tmp_path / "out", tmp_path / "secret"
    out.mkdir()
    secret.write_text("the person's")
    secret.chmod(0o600)
    (out / "base.odex").write_text("code")
    real = Path.rename

    def rename(self, target):
        if self.parent == out:
            self.unlink()
            self.symlink_to(secret)
        return real(self, target)

    monkeypatch.setattr(Path, "rename", rename)
    with pytest.raises(Problem):
        install._take(out, lambda n: True, tmp_path / "into")
    assert secret.stat().st_mode & 0o777 == 0o600


def test_an_app_whose_description_is_damaged_can_be_removed(tmp_path, apps):
    put(tmp_path, apps, Box(part()))
    (apps.current(APP) / "info.json").write_text("{")
    with pytest.raises(Problem, match="remove"):
        put(tmp_path, apps, Box(part()))
    apps.remove(APP)
    assert apps.installed() == []


def test_a_zip_with_an_endless_list_of_files_is_not_read(tmp_path):
    file = tmp_path / "a.apks"
    with zipfile.ZipFile(file, "w") as made:
        made.writestr("base.apk", b"x")
    data = bytearray(file.read_bytes())
    # The size of the list, as the end of the zip states it.
    data[-10:-6] = (bundles.LARGEST_LIST + 1).to_bytes(4, "little")
    file.write_bytes(data)
    with pytest.raises(Problem, match="too many"):
        bundles.open_zip(file)
    # The larger kind of zip, whose list may be of any size. Android does not take it either.
    file.write_bytes(bytes(data[:-22]) + b"PK\6\7" + bytes(16) + bytes(data[-22:]))
    with pytest.raises(Problem, match="too many"):
        bundles.open_zip(file)


def test_a_running_app_cannot_be_removed(tmp_path, apps):
    put(tmp_path, apps, Box(part()))
    with apps.locked():
        held = apps.hold(APP)
    with pytest.raises(library.StillRunning):
        apps.remove(APP)
    assert apps.current(APP)
    os.close(held)
    apps.remove(APP)
    assert apps.installed() == []


def test_a_new_version_is_not_called_started_because_the_old_one_drew(tmp_path, apps):
    put(tmp_path, apps, Box(part()))
    old = apps.current(APP)
    apps.started(APP, old)
    put(tmp_path, apps, Box(part(version=2)))
    apps.started(APP, old)
    assert (apps.folder(APP) / "previous").resolve() == old.resolve()


def test_nobody_is_locked_out_while_the_person_is_asked(tmp_path, apps):
    def while_asked(summary) -> bool:
        with open(apps.apps / ".lock", "a") as file:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with apps.locked():
            apps.clean()
        return True

    assert install.install(package(tmp_path), apps, Box(part()), while_asked) == APP


def test_what_changed_while_the_person_was_asked_is_not_overwritten(tmp_path, apps):
    put(tmp_path, apps, Box(part()))

    def meanwhile(summary) -> bool:
        put(tmp_path, apps, Box(part(version=3)))
        return True

    with pytest.raises(Problem, match="changed while"):
        install.install(package(tmp_path), apps, Box(part(version=2)), meanwhile)
    assert apps.info(APP)["version_code"] == 3


def test_prepared_code_is_made_again_for_another_android(tmp_path, apps):
    put(tmp_path, apps, Box(part()))
    before = apps.current(APP)
    toolbox = Box(part())
    toolbox.parts = SimpleNamespace(version="newer")
    install.prepare_again(APP, apps, toolbox)
    assert apps.info(APP)["android"] == "newer"
    assert (apps.current(APP) / "base.apk").stat().st_ino and apps.current(APP) != before
    assert (apps.current(APP) / "oat/x86_64/base.odex").exists()
