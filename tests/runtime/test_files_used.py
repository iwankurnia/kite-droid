"""The list of Android's files is whole, and the tree that the tests run in holds it and nothing else."""

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("files_used", ROOT / "tools/files_used.py")
files_used = importlib.util.module_from_spec(spec)
spec.loader.exec_module(files_used)

pytestmark = pytest.mark.needs_android
ANDROID = ROOT / "cache/android"


def test_the_list_is_whole():
    wrong = files_used.missing(ANDROID, files_used.read_list())
    assert not wrong, "platform/files.toml is not whole:\n" + "\n".join(wrong[:40])


def test_the_tree_holds_the_listed_files_and_no_other():
    assert files_used.files_of(ROOT / "cache/android-used") == files_used.read_list(), "run tools/kd build"


@pytest.mark.parametrize(
    "left_out",
    [
        "system/lib64/libhwui.so",
        "system/fonts/Roboto-Regular.ttf",
        "apex/com.android.runtime/lib64/bionic/libc.so",
        "system/framework/framework.jar",
        "apex/com.android.virt/javalib/framework-virtualization.jar",
    ],
)
def test_a_file_left_out_is_named(left_out):
    wrong = files_used.missing(ANDROID, files_used.read_list() - {left_out})
    assert any(line.startswith(f"{left_out}:") for line in wrong), wrong[:5]
