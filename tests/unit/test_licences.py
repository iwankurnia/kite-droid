"""tools/licences.py and tools/api_diff.py."""

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"tools/{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


licences = load("licences")
api_diff = load("api_diff")


def package(folder: Path, files: dict) -> list[str]:
    for name, data in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)
    return sorted(files)


def faults(tmp_path, files: dict, android: dict | None = None) -> str:
    names = package(tmp_path / "package", files)
    package(tmp_path / "android", android or {"system/framework/services.jar": b"theirs"})
    return "\n".join(licences.faults(tmp_path / "package", names, [tmp_path / "android"]))


def test_our_own_files_pass_and_media_says_what_is_in_it(tmp_path):
    ours = {"host/kitedroid/cli.py": b"a", "build/kite-droid.jar": b"PK", "build/bridge/libkd_media.so": b"b"}
    assert faults(tmp_path, ours) == ""
    assert "FFmpeg" in licences.licence_of("build/bridge/libkd_media.so")


def test_a_file_without_a_licence_fails(tmp_path):
    files = {"host/extra/blob.bin": b"?", "build/native/libkd_redirect_fixture.so": b"t"}
    assert faults(tmp_path, files).count("has no licence") == 2


def test_android_s_files_fail_whatever_they_are_called(tmp_path):
    said = faults(tmp_path, {"build/native/libx.so": b"libc of theirs"}, {"lib64/libc.so": b"libc of theirs"})
    assert "is one of Android's files" in said


def test_what_is_made_from_android_s_files_fails_by_its_kind(tmp_path):
    said = faults(tmp_path, {"platform/boot.art": b"art\n", "host/kitedroid/data/x.toml": b"dex\n035"})
    assert said.count("of a kind that only") == 2


class Fake:
    def __init__(self, classes: dict):
        self.classes = classes

    def get(self, name):
        return self.classes.get(name)

    shapes = api_diff.Classes.shapes


def one(*members, parent=""):
    return api_diff.api_check.ClassFile("x", parent, [], declares=set(members))


def test_what_differs_in_what_we_use():
    old = Fake({"a/B": one(("f", "()V"), ("g", "()V")), "a/C": one(), "a/D": one(parent="a/B")})
    new = Fake({"a/B": one(("f", "(I)V")), "a/D": one(parent="a/B")})
    used = ["a/B", "a/B.f:()V", "a/B.g:()V", "a/C", "a/D.f:()V"]
    assert api_diff.changes(used, old, new) == [
        "changed  a/B.f:()V  now (I)V",
        "gone  a/B.g:()V",
        "gone  a/C",
        "changed  a/D.f:()V  now (I)V",
    ]
